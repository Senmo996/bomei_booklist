import argparse
import time

from bili import read_json
from douban import enrich, pins_for, scores_for
from extract import ROOT
from report import read_videos, report, summarize


def update(watch):
    last_change = time.monotonic()
    previous = -1
    while True:
        videos, pending, _ = read_videos()
        if len(videos) != previous:
            last_change = time.monotonic()
            previous = len(videos)
        books = summarize(videos, read_json(ROOT / "corrections.json"))
        cache = scores_for(ROOT)
        pins = pins_for(ROOT)
        todo = [book for book in books if not book["uncertain"] and (
            book["title"] not in cache or
            (book["title"] in pins and str(pins[book["title"]]) != cache[book["title"]].get("id"))
        )]
        todo.sort(key=lambda book: book["board"] == "待判")
        if not todo:
            report()
            if not pending or not watch or time.monotonic() - last_change > 900:
                break
            time.sleep(90)
            continue
        print(f"待查询 {len(todo)} 本，优先查询红黑榜。", flush=True)
        if not enrich(ROOT, todo[:30], "missing"):
            report()
            break
        report()
        last_change = time.monotonic()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从豆瓣读书补齐书目评分。")
    parser.add_argument("--watch", action="store_true", help="等待提取进度，连续 15 分钟无新增时退出")
    update(parser.parse_args().watch)
