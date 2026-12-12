"""Discover uploads, transcribe only missing videos and rebuild the public booklist."""
import argparse
import asyncio
import os
import tempfile
import time
from contextlib import closing
from pathlib import Path

from analyze import checked
from bili import BV, BiliError, Client, read_json, save, save_json, uploads
from collect import UID
from douban import enrich
from extract import ROOT, ollama_extract, prompt, validate
from report import compact_video, library_path, read_videos, report, summarize

MANIFEST = ROOT / "data" / f"author-{UID}.txt"
WORK = ROOT / ".cache" / "weekly"
PLAN = WORK / "new.json"
REPORT = ROOT / "reports" / "booklist.json"


def summary(message):
    print(message, flush=True)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(message + "\n\n")


def unique_ids(values):
    ids = list(dict.fromkeys(values))
    if not all(isinstance(b, str) and BV.fullmatch(b) for b in ids):
        raise ValueError("投稿清单存在无效 BV 号")
    return ids


def known_ids():
    ids = unique_ids(MANIFEST.read_text(encoding="utf-8-sig").splitlines())
    if not ids or any(not library_path(b).is_file() for b in ids):
        raise ValueError("归档缺失，请先恢复投稿清单对应的书评文件")
    return ids


async def discover(known):
    # Never replace the historic manifest with a partial or shorter remote list.
    WORK.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        target = Path(tmp) / "latest.txt"
        latest = await uploads(UID, 30, target)
        seen = set(known)
        if not latest:
            raise RuntimeError("B 站返回空列表，无法判断是否有更新")
        if len(latest) == 30 and latest[-1] not in seen:
            latest = await uploads(UID, None, target)
        return [bv for bv in unique_ids(latest) if bv not in seen]


def check():
    known = known_ids()
    manual = os.environ.get("BOOKLIST_BVID", "").strip()
    if manual:
        candidates = unique_ids(manual.split())
        new = [bv for bv in candidates if bv not in known]
    else:
        new = asyncio.run(discover(known))
    save_json(PLAN, new)
    summary(f"已记录 {len(known)} 条投稿，本次发现 {len(new)} 条新投稿。")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write("has_new=" + ("true" if new else "false") + "\n")


def segments_in_batches(segments, limit=2300):
    batch = []
    size = 0
    for segment in segments:
        length = len(segment["text"]) + 12
        if batch and size + length > limit:
            yield batch
            # Keep a little context across a book review split in two.
            batch = batch[-1:] if len(batch[-1]["text"]) < 480 else []
            size = sum(len(s["text"]) + 12 for s in batch)
        batch.append(segment)
        size += length
    if batch:
        yield batch


def parse_batch(video, segments, aliases, model):
    part = {**video, "segments": segments}
    instruction = prompt(part, aliases)
    for attempt in range(2):
        try:
            result = ollama_extract(instruction, model, timeout=1500)
            valid, rejected = checked(part, result, aliases)
            if not rejected:
                return valid["items"]
        except (ValueError, KeyError, TypeError):
            pass
        if attempt == 0:
            instruction = ("请重新提取。书名原文和引文必须逐字出现在对应编号的转写中。"
                           "使用给出的原编号，遇到不确定的识别结果请标记 uncertain。\n" + instruction)
    if len(segments) > 2:
        split = len(segments) // 2
        return (parse_batch(video, segments[:split], aliases, model)
                + parse_batch(video, segments[split:], aliases, model))
    raise ValueError("模型输出未通过书名和引文校验")


def analyze_video(video, model):
    if sum(len(row["text"]) for row in video["segments"]) < 6:
        raise ValueError("视频缺少可分析的口播，需核对画面")
    aliases = read_json(ROOT / "aliases.json")
    entries = {}
    for batch in segments_in_batches(video["segments"]):
        rows = parse_batch(video, batch, aliases, model)
        for item in validate(video, {"items": rows}, aliases):
            item["method"] = "自动提取"
            old = entries.get(item["key"])
            if old:
                if old["verdict"] != "未定" or item["verdict"] == "未定":
                    if not old.get("xiong_quote") and item.get("xiong_quote"):
                        old.update(xiong_id=item["xiong_id"], xiong_quote=item["xiong_quote"])
                    continue
                item["mention"] = old["mention"]
                if not item.get("xiong_quote") and old.get("xiong_quote"):
                    item.update(xiong_id=old["xiong_id"], xiong_quote=old["xiong_quote"])
            entries[item["key"]] = item
    items = sorted(entries.values(), key=lambda item: (
        (item["mention"] or {}).get("page", 0), (item["mention"] or {}).get("start", 0)))
    if not items:
        raise ValueError("没有提取到书目，未将该视频标记为已完成")
    return compact_video({**video, "items": items})


def process(bv, model):
    args = argparse.Namespace(command="author", mid=UID, audio_only=False,
                              keep_audio=False, threads=4)
    client = Client(bv)
    with closing(client.session):
        video = client.collect(WORK / bv, args)
    if video["mid"] != UID or video["bvid"] != bv:
        raise ValueError("投稿来源与目标不符")
    return analyze_video(video, model)


def update(model):
    known = known_ids()
    plan = [bv for bv in unique_ids(read_json(PLAN)) if bv not in known]
    if not plan:
        return
    before = read_json(REPORT)["books"]
    completed = []
    for bv in reversed(plan):
        print(f"处理 {bv}", flush=True)
        try:
            archive = process(bv, model)
            save_json(library_path(bv), archive)
            completed.append(bv)
        except Exception as exc:
            # Do not log temporary audio URLs, model output or request credentials.
            summary(f"未完成 {bv}（{type(exc).__name__}），保留旧记录，下次重试。")
            if isinstance(exc, BiliError):
                break
        time.sleep(2)
    if completed:
        save(MANIFEST, "\n".join(list(reversed(completed)) + known) + "\n")
        videos, pending, rejected = read_videos()
        if pending or rejected:
            raise ValueError("存在未通过校验的投稿，停止更新报告")
        books = summarize(videos, read_json(ROOT / "corrections.json"))
        titles = {b["title"] for b in before}
        new = [b for b in books if b["title"] not in titles]
        if new:
            enrich(ROOT, new, "missing")
        if report():
            raise RuntimeError("报告未生成完整")
        summary(f"新增 {len(completed)} 条投稿、{len(new)} 本书，去重后共 {len(books)} 本。")
    missing = [bv for bv in plan if bv not in completed]
    save_json(WORK / "retry.json", missing)
    if missing:
        summary("需要重试的 BV 号为 " + " ".join(missing))
    if not completed:
        raise RuntimeError("本次未成功处理新投稿，未修改书单")


def export():
    videos, pending, rejected = read_videos()
    if pending or rejected:
        raise ValueError("请先完成全部提取并核对失败项")
    for video in videos:
        if video["mid"] != UID or not BV.fullmatch(video["bvid"]):
            raise ValueError("书评归档只能包含目标 UP 主的投稿")
        if "segments" in video:
            save_json(library_path(video["bvid"]), compact_video(video))
    summary(f"已整理 {len(videos)} 条投稿的书评归档。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=("check", "update", "export"))
    cli.add_argument("--model", default="qwen3:4b-instruct")
    opts = cli.parse_args()
    if opts.command == "check":
        check()
    elif opts.command == "update":
        update(opts.model)
    else:
        export()
