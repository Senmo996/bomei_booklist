import time
from argparse import Namespace
from contextlib import closing
from pathlib import Path

from bili import BiliError, Client, save, video_id
from booklist import transcript_text
from report import library_path


ROOT = Path(__file__).resolve().parent
UID = 207610257


def catalog():
    path = ROOT / "data" / f"author-{UID}.txt"
    if not path.exists():
        path = path.with_suffix(".partial.txt")
    return list(dict.fromkeys(video_id(raw) for raw in path.read_text(encoding="utf-8-sig").splitlines()))


def collect():
    args = Namespace(command="author", mid=UID, audio_only=False, keep_audio=False, threads=4)
    attempted = set()
    while True:
        ids = catalog()
        todo = [bvid for bvid in reversed(ids) if bvid not in attempted]
        if not todo:
            break
        bvid = todo[0]
        attempted.add(bvid)
        directory = ROOT / "data" / bvid
        if library_path(bvid).is_file() or (directory / "transcript.json").exists():
            continue
        print(f"[{len(attempted)}/{len(ids)}] {bvid}", flush=True)
        client = Client(bvid)
        try:
            with closing(client.session):
                video = client.collect(directory, args)
            save(directory / "transcript.txt", transcript_text(video))
            print(f"  完成 {video['date']} {video['title']}", flush=True)
        except Exception as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            print(f"  失败：{type(error).__name__} {status or str(error)[:100]}", flush=True)
            if isinstance(error, BiliError) or status in (403, 412, 429):
                raise SystemExit("访问受限，停止采集；稍后重新运行即可从断点继续。")
        time.sleep(2)
    print("清单已遍历完成。", flush=True)


if __name__ == "__main__":
    collect()
