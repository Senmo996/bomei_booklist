"""Exercise the scheduled update offline using small synthetic uploads."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import report
import weekly
from bili import read_json, save, save_json


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for module, values in (
            (report, {"ROOT": self.root}),
            (weekly, {"ROOT": self.root, "WORK": self.root / ".cache",
                      "MANIFEST": self.root / "data/author-207610257.txt",
                      "REPORT": self.root / "reports/booklist.json", "PLAN": self.root / ".cache/new.json"}),
        ):
            changed = patch.multiple(module, **values)
            changed.start()
            self.addCleanup(changed.stop)
        for key, value in {
            "source_rules": {"sources": {}, "reviews": {}}, "aliases": {}, "repairs": {},
            "corrections": {}, "metadata": {"authors": {}, "homonyms": []}, "xiong_ratings": {}
        }.items():
            save_json(self.root / (key + ".json"), value)
        save(self.root / "reader.html", "__DATASET__")
        self.first = self.video(1, "天光")
        save_json(report.library_path(self.first["bvid"]), report.compact_video(self.first))
        save(weekly.MANIFEST, self.first["bvid"] + "\n")
        self.assertFalse(report.report())

    @staticmethod
    def video(day, title, verdict="未定", kind="月度书评"):
        point = {"page": 1, "start": 10, "text": "不应发布的完整转写"}
        return {"bvid": f"BV{day:010d}", "mid": weekly.UID, "date": f"2026-01-{day:02d}",
                "up": "示例", "title": kind, "description": "", "segments": [point],
                "pages": [{"page": 1, "duration": 30}], "items": [
                    {"title": title, "author": "甲", "verdict": verdict, "category": "历史与古典",
                     "quote": "举例", "reason": "举例", "rating": "", "uncertain": False,
                     "mention": point, "evidence": point, "method": "自动提取"}]}

    def test_only_scan_unseen(self):
        ids = weekly.known_ids()
        new = "BV0000000002"
        with patch("weekly.uploads", AsyncMock(return_value=[new, new] + ids)):
            self.assertEqual(asyncio.run(weekly.discover(ids)), [new])
        with patch("weekly.uploads", AsyncMock(return_value=ids)):
            self.assertEqual(asyncio.run(weekly.discover(ids)), [])
        with patch("weekly.uploads", AsyncMock(return_value=[])), self.assertRaises(RuntimeError):
            asyncio.run(weekly.discover(ids))

    @patch("weekly.summary")
    @patch("weekly.time.sleep")
    @patch("weekly.enrich")
    def test_add_merge_exclude_and_repeat(self, enrich, sleep, summary):
        added = [self.video(2, "天光", "推荐"), self.video(3, "午后", "不推荐"),
                 self.video(4, "旁白", "推荐", "开箱")]
        records = {v["bvid"]: report.compact_video(v) for v in added}
        save_json(weekly.PLAN, list(reversed(records)))
        with patch("weekly.process", side_effect=lambda bv, model: records[bv]) as ingest:
            weekly.update("local")
            updated = weekly.REPORT.read_bytes()
            weekly.update("local")
            self.assertEqual(ingest.call_count, 3)
            self.assertEqual(updated, weekly.REPORT.read_bytes())
        self.assertEqual(len(weekly.known_ids()), 4)
        a, b = read_json(weekly.REPORT)["books"]
        self.assertEqual((a["first"]["date"], a["board"], b["board"]), ("2026-01-01", "红榜", "黑榜"))
        self.assertEqual([item["title"] for item in enrich.call_args.args[1]], ["午后"])
        for bv in records:
            self.assertNotIn("不应发布的完整转写", report.library_path(bv).read_text(encoding="utf-8"))

    @patch("weekly.summary")
    @patch("weekly.time.sleep")
    def test_retry_after_failure(self, sleep, summary):
        save_json(weekly.PLAN, ["BV0000000002"])
        before = weekly.REPORT.read_bytes()
        with patch("weekly.process", side_effect=RuntimeError("offline")), self.assertRaises(RuntimeError):
            weekly.update("local")
        self.assertEqual(weekly.REPORT.read_bytes(), before)
        self.assertEqual(weekly.known_ids(), [self.first["bvid"]])
        self.assertEqual(read_json(weekly.WORK / "retry.json"), ["BV0000000002"])

    def test_model_quote_must_match_transcript(self):
        video = self.video(2, "天光")
        video["segments"][0].update(id=1, text="天光真的很好看")
        row = dict(raw_title="天光", title_id=1, evidence_id=1, verdict="推荐", reason="精彩",
                   quote="真的很好看", uncertain=False, rating="")
        with patch("weekly.ollama_extract", return_value={"items": [row]}):
            self.assertEqual(weekly.analyze_video(video, "local")["items"][0]["title"], "天光")
        with patch("weekly.ollama_extract", return_value={"items": [dict(row, quote="编造的引文")]}):
            with self.assertRaises(ValueError):
                weekly.analyze_video(video, "local")
