"""Offline regression tests. Run with python -m unittest -v."""
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import requests

from bili import save_json
from douban import Douban, edition, enrich, load_douban_session, parse_subject
from extract import validate
from report import dedicated_review, excluded_source, key_for, summarize, xiong_rating


def video(day, title, verdict="未定", author="", *, uncertain=False, second=8):
    pos = {"page": 1, "start": second}
    return {
        "date": "2025-03-%02d" % day, "bvid": "BV%010d" % day,
        "pubdate": 1000 * day, "pages": [{}], "items": [{
            "title": title, "author": author, "category": "本格解谜",
            "uncertain": uncertain, "verdict": verdict, "rating": "", "reason": "单元测试",
            "quote": "原文", "mention": pos, "evidence": pos, "method": "测试",
        }],
    }


class BooklistTest(unittest.TestCase):
    def test_later_personal_score_has_own_timestamp(self):
        first = video(1, "星之书")
        opinion = video(2, "星之书", "不推荐")
        later = video(3, "星之書", "推荐", second=36)
        later["segments"] = [{"id": 7, "page": 1, "start": 45, "text": "豆瓣评分7点1分，熊熊评分8点2分。"}]
        later["items"][0].update(xiong_id=7, xiong_quote="熊熊评分8点2分", rating="8.2分")
        again = video(4, "星之书", "推荐")
        again["items"][0]["mention"]["text"] = "星之书，熊熊打分九分"
        book, = summarize([again, later, first, opinion], {"*": {"星之書": "星之书"}})
        self.assertEqual(book["board"], "黑榜")
        self.assertEqual(book["first"]["bvid"], first["bvid"])
        self.assertEqual(book["evidence"]["bvid"], opinion["bvid"])
        score = book["xiong_rating"]
        self.assertEqual(score["score"], 8.2)
        self.assertEqual(score["source"]["bvid"], later["bvid"])
        self.assertTrue(score["source"]["url"].endswith("&t=45"))

    def test_xiong_label_does_not_take_other_ratings(self):
        v = video(7, "纸城", "推荐")
        item = v["items"][0]
        item.update(rating="8.6分", raw_title="纸城")
        for text in ["五星推荐", "豆瓣评分8.6分", "只给故事打7分", "第一名",
                     "熊熊评分88分", "熊熊评分8分到9分", "熊熊打分8.5分左右",
                     "熊熊评分三星半", "另一部作品《晨》熊熊评分9分"]:
            with self.subTest(text=text):
                item["mention"]["text"] = "纸城，" + text
                self.assertIsNone(xiong_rating(v, item, None))
        item["mention"]["text"] = "纸城，豆瓣评分7点1分，雄熊评分8点2分。"
        self.assertEqual(xiong_rating(v, item, None)["score"], 8.2)
        item["mention"]["text"] = "纸城，熊熊打分八点五分。"
        self.assertEqual(xiong_rating(v, item, None)["score"], 8.5)
        item.update(xiong_id=99, xiong_quote="熊熊打分9分")
        self.assertIsNone(xiong_rating(v, item, None))

    def test_unreviewed_and_excluded_video_scores_do_not_leak(self):
        first = video(5, "晴空", "推荐")
        for day, kind in enumerate(["开箱","藏书盘点","年度阅读回顾","书店探店"], 6):
            later = dict(video(day, "晴空"), title=kind)
            later["items"][0]["mention"]["text"] = "晴空熊熊评分9分"
            book, = summarize([first, later], {})
            self.assertIsNone(book["xiong_rating"])
        preview = dict(video(1, "晴空"), title="开箱")
        first["items"][0].update(reviewed=False)
        first["items"][0]["mention"]["text"] = "晴空熊熊评分9分"
        self.assertEqual(summarize([preview, first], {}), [])

    def test_scoped_video_rating(self):
        v = video(1, "两册")
        i = v["items"][0]
        frame = {"score": 8.5, "start": 97, "scope": "两册合评"}
        result = xiong_rating(v, i, frame)
        self.assertEqual(result["scope"], "两册合评")
        self.assertTrue(result["source"]["url"].endswith("&t=97"))
        with self.assertRaises(ValueError):
            xiong_rating(v, i, dict(frame, score=85))

    def test_source_types(self):
        for title, kind in [
            ("新书开箱", "开箱"), ("一口气拆40本推理小说", "开箱"),
            ("我的藏书大盘点", "藏书盘点"), ("参观我的书房", "藏书盘点"),
            ("2000本书｜我的推理书房Room Tour", "藏书盘点"),
            ("探店西西弗书店", "书店探店"), ("年度阅读回顾", "年度阅读回顾"),
            ("【盘点】3分钟回顾2023我读的220本", "年度阅读回顾"),
            ("年度黑榜TOP10", None), ("2025年度书单", None), ("7月推理月度复盘", None),
        ]:
            with self.subTest(title=title):
                doc = dict(video(1, "星"), title=title)
                self.assertEqual(excluded_source(doc, {}), kind)
                self.assertIsNone(excluded_source(doc, {doc["bvid"]: "保留"}))
        doc = dict(video(1, "星"), segments=[{"text": "大家好，欢迎来到我的开箱时间。"}])
        self.assertEqual(excluded_source(doc, {}), "开箱")
        doc["segments"] = [{"text": "上次开箱时提过的几本书今天读完了。"}]
        self.assertIsNone(excluded_source(doc, {}))

    def test_excluded_source_requires_later_review(self):
        first = dict(video(1, "星之書", "推荐"), title="开箱")
        later = dict(video(2, "星之书", "个人不喜欢"), title="藏书盘点")
        passing = video(3, "星之书", "推荐")
        passing["items"][0]["reviewed"] = False
        docs = [video(4, "星之书"), passing, later, first]
        fixes = {"*": {"星之書": "星之书"}}
        stats = {}
        self.assertEqual(summarize(docs, fixes, stats), [])
        self.assertEqual(stats["omitted_books"], 1)
        self.assertEqual(stats["excluded_videos"], {"开箱": 1, "藏书盘点": 1})
        mixed = video(5, "星之书")
        mixed["items"][0]["reviewed"] = True
        pending, = summarize([mixed] + docs, fixes)
        self.assertEqual(pending["board"], "待判")
        opinion = video(6, "星之书", "不推荐")
        opinion["items"][0]["reviewed"] = True
        book, = summarize([opinion, mixed] + docs, fixes, stats)
        self.assertEqual(stats["later_reviewed_books"], 1)
        self.assertEqual(book["board"], "黑榜")
        self.assertEqual(book["first"]["bvid"], mixed["bvid"])
        self.assertEqual(book["evidence"]["bvid"], opinion["bvid"])

    def test_valid_earlier_mention_survives(self):
        first = video(1, "书甲")
        display = dict(video(2, "书甲", "推荐"), title="探店")
        recap = dict(video(3, "书甲", "不推荐"), title="年度阅读回顾")
        pending, = summarize([recap, display, first], {})
        self.assertEqual(pending["board"], "待判")
        self.assertEqual(pending["evidence"]["bvid"], first["bvid"])
        self.assertEqual(summarize([display, recap], {}), [])

    def test_reviewed_field_and_legacy_data(self):
        doc = dict(video(1, "书甲"), title="书甲", description="", segments=[])
        item = dict(title="书甲", raw_title="书甲", title_id=0, evidence_id=0,
                    quote="书甲", verdict="未定", uncertain=False, reason="有褒有贬", rating="")
        old, = validate(doc, {"items": [item]}, {})
        self.assertFalse(dedicated_review(old, "书甲", {}))
        self.assertTrue(dedicated_review(old, "书甲", {"书甲": True}))
        new, = validate(doc, {"items": [dict(item, reviewed=True)]}, {})
        self.assertTrue(dedicated_review(new, "书甲", {}))
        self.assertFalse(dedicated_review(new, "书甲", {"*": False}))
        with self.assertRaises(ValueError):
            validate(doc, {"items": [dict(item, reviewed="false")]}, {})

    def test_first_mention_and_first_opinion(self):
        early = video(2, "星之书")
        later = video(4, "星之書", "推荐")
        changed = video(7, "星之书", "不推荐")
        book, = summarize([changed, later, early], {"*": {"星之書": "星之书"}})
        self.assertEqual(book["first"]["date"], early["date"])
        self.assertEqual(book["evidence"]["date"], later["date"])
        self.assertEqual(book["board"], "红榜")

    def test_same_day(self):
        first = video(2, "晴空", "个人不喜欢")
        later = video(2, "晴空", "推荐")
        later["pubdate"] += 7
        book, = summarize([later, first], {})
        self.assertEqual(book["board"], "黑榜")

    def test_keep_pending(self):
        words = [video(1, "甲书"), video(2, "乙书", "推荐", uncertain=True)]
        self.assertEqual([b["board"] for b in summarize(words, {})], ["待判", "待判"])

    def test_distinct_authors_and_volumes(self):
        books = summarize([video(3, "替身", "推荐", "绫辻行人"),
                           video(4, "替身", "未定", "苔丝·格里森"),
                           video(5, "替身2001", "不推荐", "绫辻行人")], {})
        self.assertEqual(len(books), 3)
        self.assertEqual(len({key_for(b["title"]) for b in books}), 3)
        self.assertEqual(key_for("X 的 悲剧"), key_for("Ｘ的悲剧"))
        self.assertNotEqual(key_for("X的悲剧"), key_for("Y的悲剧"))

    def test_ambiguous_edition(self):
        options = [{"title": "同名", "type": "b", "id": idx, "author_name": author}
                   for idx, author in enumerate(["甲乙丙", "丁戊己"], 1)]
        self.assertIsNone(edition("同名", "", options))
        self.assertEqual(edition("同名", "丁戊己", options), "2")
        self.assertIsNone(edition("同名", "庚辛壬", options))

    def test_no_score(self):
        title = '<h1><span property="v:itemreviewed">甲</span></h1>'
        for msg in ("目前无人评价", "评价人数不足", "暂无评分"):
            self.assertIsNone(parse_subject(title + msg)["rating"])
        with self.assertRaises(ValueError):
            parse_subject("<h1>验证请求</h1>")
        page = title + '<div property="v:average">8.7</div><i property="v:votes">1,005</i>'
        self.assertEqual(parse_subject(page)["votes"], 1005)

    def test_subject_author_and_translator(self):
        title = '<h1><span property="v:itemreviewed">星之书</span></h1>暂无评分'
        info = ('<div id="info"><span><span class="pl"> 作者: </span>'
                '<a> [英] 星甲 </a> / <a>【美】星乙</a></span><br>'
                '<span class="pl">译者:</span>丙<br></div>')
        self.assertEqual(parse_subject(title + info)["author"], "星甲、星乙")
        self.assertEqual(parse_subject(title + '<div id="info"><span class="pl">作者：</span>某人<br>出版社</div>')["author"], "某人")
        self.assertEqual(parse_subject(title + info.replace('作者', '编剧'))["author"], "")

    def test_scoped_cookie_file(self):
        with tempfile.TemporaryDirectory() as tmp, requests.Session() as session:
            path = Path(tmp) / "test.txt"
            header = "# Netscape HTTP Cookie File\n"
            path.write_text(header + "#HttpOnly_.douban.com\tTRUE\t/\tTRUE\t0\texpired\tunused\n"
                            ".example.org\tTRUE\t/\tTRUE\t\tother\tunused\n"
                            ".douban.com\tTRUE\t/\tFALSE\t\tdemo\tfixture\n", encoding="ascii")
            load_douban_session(session, str(path))
            self.assertEqual([(c.name, c.domain, c.secure) for c in session.cookies],
                             [("demo", "book.douban.com", True)])
            with self.assertRaises(ValueError):
                Douban(session).get("https://book.douban.com.example.org/")
            path.write_text(header + "malformed_fixture\n", encoding="ascii")
            log = StringIO()
            with redirect_stderr(log), self.assertRaises(ValueError) as err:
                load_douban_session(session, str(path))
            self.assertNotIn("malformed_fixture", str(err.exception) + log.getvalue())

    def test_only_retry_incomplete_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            books = summarize([video(1, "星甲"), video(2, "星乙", author="甲"),
                               video(3, "星丙", author="乙"), video(4, "星丁", uncertain=True)], {})
            save_json(root / "data" / "douban.json", {
                "星甲": {"id": "42", "rating": 8.3, "votes": 100}, "星乙": {"id": None},
                "星丙": {"id": "44", "rating": 7.2}})
            results = [{"id": "42", "rating": None, "author": "作者甲"},
                       {"id": "43", "rating": 7.6, "author": "原名"}]
            with patch("douban.Douban.lookup", side_effect=results) as lookup, patch.dict("os.environ", {"DOUBAN_COOKIE_FILE": ""}):
                self.assertTrue(enrich(root, books, "retry"))
                self.assertEqual(lookup.call_count, 2)
            self.assertEqual(books[0]["author"], "作者甲")
            self.assertEqual(books[0]["douban"]["rating"], 8.3)
            self.assertEqual(books[1]["author"], "甲")
            self.assertEqual(books[1]["douban"]["rating"], 7.6)
            self.assertIsNone(books[3]["douban"])
            self.assertTrue(enrich(root, books, "offline"))
            self.assertEqual(books[0]["douban"]["votes"], 100)

    def test_index_and_historical_scores(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            books = summarize([video(1, "星甲", author="作者"), video(2, "星乙", author="作者")], {})
            archive = root / "data" / "index_scores.json"
            records = {"星甲": {"id": None, "rating": 7.1, "source_url": books[0]["first"]["url"],
                               "video_date": "2025-03-01"},
                       "星乙": {"id": None, "rating": 8.1, "source_url": "https://book.douban.com/tag/test"}}
            save_json(archive, records)
            with patch("douban.Douban.lookup", side_effect=AssertionError("network")), patch.dict("os.environ", {"DOUBAN_COOKIE_FILE": ""}):
                self.assertTrue(enrich(root, books, "retry"))
            self.assertEqual(books[0]["douban"]["source"], "视频快照")
            self.assertEqual(books[1]["douban"]["source"], "网页索引")
            records["星甲"]["source_url"] = "https://www.bilibili.com.example.org/"
            save_json(archive, records)
            with self.assertRaises(ValueError):
                enrich(root, books, "offline")
            save_json(root / "douban_ids.json", {"星甲": "77"})
            enrich(root, books, "offline")
            self.assertIsNone(books[0]["douban"]["rating"])

    def test_cached_report_never_calls_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_json(root / "douban_ids.json", {"星之书": "77"})
            save_json(root / "data" / "douban.json", {"星之书": {"id": "17", "rating": 9.2}})
            books = summarize([video(1, "星之书")], {})
            with patch("requests.Session.get", side_effect=AssertionError("network")), patch.dict("os.environ", {"DOUBAN_COOKIE_FILE": "unreadable"}):
                enrich(root, books, "offline")
            self.assertEqual(books[0]["douban"]["url"], "https://book.douban.com/subject/77/")
            self.assertIsNone(books[0]["douban"]["rating"])
            self.assertEqual(books[0]["board"], "待判")


if __name__ == "__main__":
    unittest.main()
