import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests

import speech


BV = re.compile(r"BV[0-9a-zA-Z]{10}(?![0-9a-zA-Z])")
SHANGHAI = timezone(timedelta(hours=8))


def video_id(raw):
    match = BV.search(raw)
    if not match:
        raise ValueError(f"不是 BV 号或视频链接：{raw}")
    return match.group()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)


def save_json(path, value):
    save(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


async def uploads(mid, limit, manifest):
    from bilibili_api import user

    channel = user.User(mid)
    partial = manifest.with_suffix(".partial.txt")
    videos = {}
    if partial.exists() and not limit:
        saved = partial.read_text(encoding="utf-8-sig").splitlines()
        if saved and len(saved) % 30 == 0:
            videos = dict.fromkeys(video_id(raw) for raw in saved)
    page = 1 + len(videos) // 30
    while True:
        try:
            result = await channel.get_videos(pn=page, ps=30)
        except Exception as error:
            reason = str(error).splitlines()[0][:120]
            raise RuntimeError(f"投稿列表第 {page} 页不可用：{reason}。请稍后再试或使用 batch 导入 BV 清单。") from error
        total = int(result["page"]["count"])
        rows = result["list"]["vlist"]
        old_size = len(videos)
        for row in rows:
            if row.get("mid") and int(row["mid"]) != mid:
                raise ValueError("列表出现其他 UP 主的投稿，已停止。")
            videos[video_id(row["bvid"])] = None
            if limit and len(videos) >= limit:
                break
        if not videos:
            raise RuntimeError("投稿列表为空，请确认 UID 和可访问性。")
        if len(videos) == old_size:
            raise RuntimeError(f"列表提前结束，只收集到 {len(videos)}/{total} 条，请稍后重试。")
        save(partial, "\n".join(videos) + "\n")
        print(f"投稿清单：{len(videos)}/{total}", flush=True)
        if len(videos) >= total or (limit and len(videos) >= limit):
            partial.replace(manifest)
            print(f"已保存：{manifest}")
            return list(videos)
        page += 1
        await asyncio.sleep(6)


class BiliError(RuntimeError):
    pass


class Client:
    def __init__(self, bvid):
        self.bvid = bvid
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0",
            "Referer": f"https://www.bilibili.com/video/{bvid}/",
        })

    def api(self, endpoint, **params):
        response = self.session.get(
            "https://api.bilibili.com/x/" + endpoint,
            params={"bvid": self.bvid, **params}, timeout=(10, 25),
        )
        if response.status_code in (403, 412, 429):
            raise BiliError(f"{endpoint} 返回 HTTP {response.status_code}，停止请求。")
        response.raise_for_status()
        result = response.json()
        code = result.get("code")
        if code in (-352, -412, -799, -403, -509):
            raise BiliError(f"{endpoint}：{code} {result.get('message')}，停止请求。")
        if code != 0 or result.get("data") is None:
            raise ValueError(f"{endpoint}：{code} {result.get('message')}")
        return result["data"]

    def subtitles(self, cid):
        player = self.api("player/wbi/v2", cid=cid)
        tracks = (player.get("subtitle") or {}).get("subtitles", [])
        chinese = [track for track in tracks if "zh" in track["lan"] and track.get("subtitle_url")]
        for track in sorted(chinese, key=lambda row: row["lan"].startswith("ai-")):
            url = urljoin("https://www.bilibili.com/", track["subtitle_url"])
            response = self.session.get(url, timeout=(10, 20))
            response.raise_for_status()
            items = [
                {"start": float(row["from"]), "end": float(row["to"]), "text": row["content"].strip()}
                for row in response.json()["body"] if row["content"].strip()
            ]
            if items:
                return {"source": "字幕:" + track["lan"], "segments": items}
        return None

    def audio(self, cid, path):
        data = self.api("player/playurl", cid=cid, fnval=16, qn=32)
        streams = (data.get("dash") or {}).get("audio") or []
        if not streams:
            raise ValueError("没有可公开读取的独立音轨，未下载视频。")
        stream = min(streams, key=lambda row: (not row["codecs"].startswith("mp4a"), -row["bandwidth"]))
        url = stream.get("baseUrl") or stream["base_url"]
        temp = path.with_suffix(".part")
        with self.session.get(url, stream=True, timeout=(15, 60)) as response:
            response.raise_for_status()
            with temp.open("wb") as output:
                for block in response.iter_content(256 * 1024):
                    output.write(block)
            expected = int(response.headers.get("Content-Length", 0))
            if not temp.stat().st_size or (expected and temp.stat().st_size != expected):
                raise ValueError("音轨下载不完整。")
        temp.replace(path)
        print(f"  音频 {path.stat().st_size / 1e6:.2f} MB", flush=True)

    def part(self, directory, cid, args):
        if not args.audio_only:
            try:
                subs = self.subtitles(cid)
                if subs:
                    return subs
            except (ValueError, KeyError, requests.Timeout) as error:
                print(f"  字幕读取失败，转用音频：{error}")
        audio = directory / f"{cid}.m4a"
        if not audio.exists():
            self.audio(cid, audio)
        start = time.monotonic()
        items = speech.transcribe(audio, args.threads)
        print(f"  本地转写 {len(items)} 段，用时 {time.monotonic() - start:.1f} 秒", flush=True)
        if not args.keep_audio:
            audio.unlink()
        return {"source": "SenseVoice", "segments": items}

    def collect(self, directory, args):
        target = directory / "transcript.json"
        if target.exists():
            cached = read_json(target)
            if cached["bvid"] != self.bvid or (args.command == "author" and cached["mid"] != args.mid):
                raise ValueError(f"缓存与请求的 BV 号或 UP 主不一致：{target}")
            return cached
        directory.mkdir(exist_ok=True, parents=True)
        info = self.api("web-interface/view")
        if info["bvid"] != self.bvid:
            raise ValueError("视频信息与请求的 BV 号不一致。")
        if args.command == "author" and info["owner"]["mid"] != args.mid:
            raise ValueError("视频与目标 UP 主不一致。")
        video = {
            "bvid": self.bvid, "title": info["title"], "mid": info["owner"]["mid"],
            "up": info["owner"]["name"], "description": info["desc"],
            "pubdate": info["pubdate"],
            "date": datetime.fromtimestamp(info["pubdate"], SHANGHAI).date().isoformat(),
            "pages": [], "segments": [],
        }
        for page in info["pages"]:
            cid = page["cid"]
            cache = directory / f"part-{cid}.json"
            if cache.exists():
                part = read_json(cache)
            else:
                part = self.part(directory, cid, args)
                if len(info["pages"]) > 1:
                    save_json(cache, part)
            video["pages"].append({
                "page": page["page"], "cid": cid, "title": page["part"],
                "duration": page["duration"], "source": part["source"],
            })
            for segment in part["segments"]:
                video["segments"].append({
                    "id": len(video["segments"]) + 1, "page": page["page"], **segment,
                })
        if not video["segments"]:
            raise ValueError("没有可分析的文本。")
        save_json(target, video)
        return video
