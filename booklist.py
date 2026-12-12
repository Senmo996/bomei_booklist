import argparse
import asyncio
import contextlib
import sys
import time
from pathlib import Path

import requests

from bili import BV, BiliError, Client, save, uploads, video_id
from extract import ROOT, extract
from report import library_path, report, timestamp


def positive(text):
    number = int(text)
    if number <= 0:
        raise argparse.ArgumentTypeError("请输入正整数")
    return number


def arguments():
    parser = argparse.ArgumentParser(description="B 站书评统计：公开字幕优先，否则仅取音轨本地转写。")
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser("report", help="重建 HTML、Markdown 和 JSON 统计书单，默认离线")
    scores = summary.add_mutually_exclusive_group()
    scores.add_argument("--refresh-douban", action="store_true", help="联网更新全部已确认书名的豆瓣评分")
    scores.add_argument("--fill-douban", action="store_true", help="只查询新书或新指定的豆瓣条目")
    scores.add_argument("--retry-douban", action="store_true", help="重查缺作者或评分的书，包括以前没匹配成功的书")
    video = commands.add_parser("video", help="一条视频（包括全部分 P）")
    video.add_argument("video", help="BV 号或含 BV 号的链接")
    author = commands.add_parser("author", help="分页读取 UP 主公开投稿")
    author.add_argument("mid", type=positive, nargs="?", default=207610257, help="UID，默认 207610257")
    author.add_argument("--list-only", action="store_true", help="只保存 BV 清单，不下载音频")
    batch = commands.add_parser("batch", help="按 UTF-8 文本中的 BV 号去重处理")
    batch.add_argument("file", type=Path)
    for sub in (author, batch):
        sub.add_argument("--limit", type=positive, help="最多处理前 N 条")
    for sub in (video, author, batch):
        sub.add_argument("--no-douban", action="store_true", help="只用缓存，不向豆瓣查询新书")
        sub.add_argument("--audio-only", action="store_true", help="新视频跳过字幕查询，只读音轨")
        sub.add_argument("--threads", type=positive, default=4, help="CPU 识别线程数，默认 4")
        sub.add_argument("--keep-audio", action="store_true", help="识别成功后仍保留音轨")
        sub.add_argument("--extract", choices=("manual", "codex", "ollama"), default="manual",
                         help="默认仅生成提取提示；codex 会发送文本给 Codex 服务并可能消耗额度")
        sub.add_argument("--model", help="Ollama 本地模型名（与 ollama list 一致）")
    args = parser.parse_args()
    if getattr(args, "extract", None) == "ollama" and not args.model:
        parser.error("--extract ollama 需要 --model 模型名")
    return args


def targets(args):
    if args.command == "video":
        return [video_id(args.video)]
    if args.command == "author":
        suffix = f"-first-{args.limit}" if args.limit else ""
        manifest = ROOT / "data" / f"author-{args.mid}{suffix}.txt"
        return asyncio.run(uploads(args.mid, args.limit, manifest))
    content = args.file.read_text(encoding="utf-8-sig")
    bvids = list(dict.fromkeys(BV.findall(content)))
    if not bvids:
        raise ValueError("清单中没有 BV 号。")
    return bvids[:args.limit]


def transcript_text(video):
    header = [video["title"], f"{video['up']} · {video['date']}", ""]
    lines = [
        f"[{item['id']:03d} · P{item['page']} {timestamp(item['start'])}] {item['text']}"
        for item in video["segments"]
    ]
    return "\n".join(header + lines) + "\n"


def main():
    args = arguments()
    if args.command == "report":
        mode = ("refresh" if args.refresh_douban else "retry" if args.retry_douban
                else "missing" if args.fill_douban else "offline")
        return int(bool(report(mode)))
    bvids = targets(args)
    if getattr(args, "list_only", False):
        return 0
    failed = False
    for index, bvid in enumerate(bvids, 1):
        if args.command == "author" and library_path(bvid).is_file():
            continue
        print(f"[{index}/{len(bvids)}] {bvid}", flush=True)
        directory = ROOT / "data" / bvid
        cached = (directory / "transcript.json").exists()
        if index > 1 and not cached:
            time.sleep(2)
        client = Client(bvid)
        try:
            with contextlib.closing(client.session):
                video = client.collect(directory, args)
            preview = directory / "transcript.txt"
            if not preview.exists() or not cached:
                save(preview, transcript_text(video))
            print(f"  {video['title']} · {'已有转写' if cached else '已保存转写'}")
            extract(video, directory, args)
        except Exception as error:
            failed = True
            print(f"  {bvid} 失败：{error}", file=sys.stderr)
            status = getattr(getattr(error, "response", None), "status_code", None)
            if isinstance(error, BiliError) or status in (403, 412, 429):
                print("服务限制访问，本批停止。已处理内容保留。", file=sys.stderr)
                break
    pending = report("offline" if args.no_douban else "missing")
    invalid = any(bvid in bvids and reason != "等待提取" for bvid, reason in pending.items())
    return int(failed or invalid)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("已停止。再次执行相同命令可以复用缓存。")
    except (RuntimeError, ValueError, OSError, requests.RequestException) as error:
        sys.exit(str(error))
