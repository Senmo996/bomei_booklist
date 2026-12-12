import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from bili import read_json, save_json
from collect import catalog
from extract import ROOT, codex_extract, prompt, validate
from report import library_path


def checked(video, result, aliases):
    lines = {row["id"]: row["text"] for row in video["segments"]}
    lines[0] = video["title"] + "\n" + video["description"]
    kept = {}
    rejected = []
    for original in result["items"]:
        row = original.copy()
        for field, index in [("raw_title", "title_id"), ("quote", "evidence_id")]:
            text = row[field].strip()
            if text and text not in lines.get(row[index], ""):
                locations = [key for key, line in lines.items() if text in line]
                if locations:
                    row[index] = min(locations, key=lambda key: abs(key - row[index]))
        try:
            item = validate(video, {"items": [row]}, aliases)[0]
        except ValueError as error:
            rejected.append({"item": original, "error": str(error)})
            continue
        prior = kept.get(item["key"])
        if prior is None:
            kept[item["key"]] = row
        elif prior["verdict"] == "未定" and row["verdict"] != "未定":
            kept[item["key"]] = {**row, "title_id": prior["title_id"], "raw_title": prior["raw_title"]}
    return {"items": list(kept.values())}, rejected


def process(bvid):
    folder = ROOT / "data" / bvid
    video = read_json(folder / "transcript.json")
    if (ROOT / "visual" / (bvid + ".json")).is_file() or sum(len(row["text"]) for row in video["segments"]) <= 5:
        print(f"画面型视频 {bvid}：不送文字模型，待核画面。", flush=True)
        return
    draft = folder / "draft.json"
    aliases = read_json(ROOT / "aliases.json")
    if draft.exists():
        result = read_json(draft)
    else:
        print(f"开始 {bvid} {video['title']}", flush=True)
        result = codex_extract(prompt(video, aliases))
        save_json(draft, result)
    output, rejected = checked(video, result, aliases)
    if rejected:
        save_json(folder / "rejected.json", rejected)
    save_json(folder / "extracted.json", output)
    print(f"完成 {bvid}：{len(output['items'])} 本，待核对 {len(rejected)} 条", flush=True)


def run(watch):
    attempted = set()
    errors = 0
    idle = time.monotonic()
    with ThreadPoolExecutor(max_workers=3) as workers:
        while True:
            pending = [bvid for bvid in reversed(catalog()) if bvid not in attempted and not library_path(bvid).is_file()
                       and not (ROOT / "data" / bvid / "extracted.json").exists()]
            ready = [bvid for bvid in pending
                     if (ROOT / "data" / bvid / "transcript.json").exists()][:3]
            if not ready:
                if not watch or not pending or time.monotonic() - idle > 480:
                    break
                time.sleep(10)
                continue
            jobs = {workers.submit(process, bvid): bvid for bvid in ready}
            for job in as_completed(jobs):
                bvid = jobs[job]
                attempted.add(bvid)
                try:
                    job.result()
                    errors = 0
                except Exception as error:
                    print(f"分析失败 {bvid}：{str(error)[:450]}", flush=True)
                    errors += 1
            if errors >= 3:
                raise SystemExit("连续出错，停止调用。")
            idle = time.monotonic()
    print("本轮提取结束。", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="对已转写的投稿调用 Codex CLI，可能消耗账户额度。")
    parser.add_argument("--watch", action="store_true", help="等待采集进度，连续 8 分钟无任务后退出")
    run(parser.parse_args().watch)
