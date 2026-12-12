import os
import time
import re
import unicodedata
import warnings
from datetime import datetime
from http.cookiejar import LoadError, MozillaCookieJar

import requests
from bs4 import BeautifulSoup

from bili import SHANGHAI, read_json, save_json


BASE = "https://book.douban.com"


def normalize(title):
    return "".join(unicodedata.normalize("NFKC", title).split()).casefold()


def matches(title, subject_title):
    name = normalize(subject_title)
    return normalize(title) in (name, name.rsplit(":", 1)[-1])


def author_key(name):
    name = re.sub(r"^\[[^\]]+\]", "", normalize(name)).removesuffix("著")
    return re.sub(r"[\W_]+", "", name)


def edition(title, author, suggestions):
    candidates = [row for row in suggestions if row.get("type") == "b" and matches(title, row["title"])]
    if not candidates:
        return None
    authors = {author_key(row.get("author_name") or "") for row in candidates}
    expected = author_key(author)
    if len(authors) == 1 and "" not in authors:
        if not expected or expected in authors:
            return str(candidates[0]["id"])
    if len(expected) >= 3:
        for row in candidates:
            if expected == author_key(row.get("author_name") or ""):
                return str(row["id"])
    return None


def pins_for(root):
    cache = root / "data" / "editions.json"
    pins = root / "douban_ids.json"
    editions = {name: code for name, code in read_json(cache).items() if code} if cache.exists() else {}
    return {**editions, **(read_json(pins) if pins.exists() else {})}


def scores_for(root):
    path = root / "data" / "douban.json"
    cache = read_json(path) if path.exists() else {}
    extra = path.with_name("edition_scores.json")
    if extra.exists():
        pins = pins_for(root)
        for name, score in read_json(extra).items():
            if score.get("id") == pins.get(name) and not cache.get(name, {}).get("id"):
                cache[name] = score
    return cache


def subject_url(subject_id):
    if not subject_id.isascii() or not subject_id.isdigit():
        raise ValueError("豆瓣条目 ID 必须为纯数字")
    return f"{BASE}/subject/{subject_id}/"


def parse_author(soup):
    info = soup.select_one("#info")
    if info is None:
        return ""
    for label in info.select(".pl"):
        if label.get_text(strip=True).rstrip(":：").strip() != "作者":
            continue
        # A plain string or several linked names may follow the same label.
        chunks = []
        for part in label.next_siblings:
            if getattr(part, "name", "") == "br" or "pl" in getattr(part, "attrs", {}).get("class", []):
                break
            chunks.append(part.get_text(" ", strip=True) if getattr(part, "name", None) else str(part))
        names = []
        for name in re.split(r"[/／]", " ".join(chunks)):
            name = re.sub(r"^\s*(?:\[[^\]]{1,10}\]|【[^】]{1,10}】|〖[^〗]{1,10}〗)\s*", "", name)
            name = re.sub(r"\s+", " ", name).strip(" :：")
            if name and name not in names:
                names.append(name)
        return "、".join(names)
    return ""


def load_douban_session(session, filename):
    """Read a user-selected Netscape file only for the book site."""
    jar = MozillaCookieJar(filename)
    try:
        # cookiejar can include a malformed cookie line in a warning.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            jar.load(ignore_discard=True)
    except (LoadError, OSError, ValueError, UnicodeError):
        raise ValueError("无法载入豆瓣 Cookie 文件，请检查路径和 Netscape 格式。") from None
    accepted = 0
    for item in jar:
        if item.domain not in ("book.douban.com", ".book.douban.com", ".douban.com") or item.is_expired():
            continue
        session.cookies.set(item.name, item.value, domain="book.douban.com", path=item.path, secure=True)
        accepted += 1
    if not accepted:
        raise ValueError("文件没有可用于豆瓣读书的有效 Cookie。")


def parse_subject(content):
    soup = BeautifulSoup(content, "html.parser")
    name = soup.select_one('h1 [property="v:itemreviewed"]')
    score = soup.select_one('[property="v:average"]')
    votes = soup.select_one('[property="v:votes"]')
    if not name:
        raise ValueError("未返回豆瓣图书详情页")
    rating = score.get_text(strip=True) if score else ""
    if not rating and not re.search("评价人数不足|暂无评分|目前无人评价", soup.get_text()):
        raise ValueError("页面未提供可辨认的评分信息")
    if rating and not 0 < float(rating) <= 10:
        raise ValueError("豆瓣评分超出范围")
    return {
        "subject_title": name.get_text(strip=True),
        "author": parse_author(soup),
        "rating": float(rating) if rating else None,
        "votes": int(votes.get_text(strip=True).replace(",", "")) if votes else None,
    }


class Douban:
    def __init__(self, session):
        self.session = session
        self.session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": BASE + "/"})
        self.last_request = 0

    def get(self, url, **params):
        if not url.startswith(BASE + "/"):
            raise ValueError("仅可向豆瓣读书发送请求")
        for attempt in range(3):
            time.sleep(max(0, 2.5 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                response = self.session.get(url, params=params, timeout=(8, 18), allow_redirects=False)
                break
            except (requests.Timeout, requests.ConnectionError):
                if attempt == 2:
                    raise
                time.sleep(4 * (attempt + 1))
        response.raise_for_status()
        if response.is_redirect and "sec.douban.com" in response.headers.get("Location", ""):
            raise ValueError("豆瓣要求安全验证，已暂停请求。可稍后运行 report --fill-douban 补全")
        if response.status_code != 200:
            raise ValueError(f"豆瓣返回 HTTP {response.status_code}")
        return response

    def lookup(self, title, pinned, author=""):
        subject_id = pinned
        if not subject_id:
            results = self.get(BASE + "/j/subject_suggest", q=title).json()
            if not isinstance(results, list):
                raise ValueError("未返回图书候选列表")
            subject_id = edition(title, author, results)
            if not subject_id:
                return {"id": None}
        details = parse_subject(self.get(subject_url(subject_id)).content)
        if not pinned and not matches(title, details["subject_title"]):
            return {"id": None}
        return {"id": subject_id, **details}


def enrich(root, books, mode):
    cache_path = root / "data" / "douban.json"
    cache = scores_for(root)
    pins = pins_for(root)
    archive_path = root / "data" / "index_scores.json"
    archived = read_json(archive_path) if archive_path.exists() else {}
    available = True
    with requests.Session() as session:
        if mode != "offline" and os.getenv("DOUBAN_COOKIE_FILE"):
            load_douban_session(session, os.environ["DOUBAN_COOKIE_FILE"])
        client = Douban(session)
        for book in books:
            if book.get("uncertain"):
                book["douban"] = None
                continue
            title = book["title"]
            pinned = str(pins.get(title, ""))
            entry = cache.get(title, {})
            if pinned and pinned != entry.get("id"):
                entry = {}
            snapshot = archived.get(title, {})
            current_id = entry.get("id") or pinned or None
            if snapshot.get("id") != current_id or (not current_id and not snapshot.get("source_url")
                                                     and snapshot.get("source") != "手动补录"):
                snapshot = {}
            have_score = (entry.get("rating") is not None or
                          (not entry.get("id") and snapshot.get("rating") is not None))
            retry = mode == "retry" and (not have_score or not (book.get("author") or entry.get("author")))
            if mode == "refresh" or (mode == "missing" and not entry) or retry:
                try:
                    target = pinned or (entry.get("id") if retry else None)
                    result = client.lookup(title, target, book.get("author", ""))
                    if result["id"] or not entry.get("id"):
                        if retry and result.get("rating") is None and entry.get("rating") is not None:
                            result = {**entry, "author": result.get("author") or entry.get("author", "")}
                        else:
                            result["checked_on"] = datetime.now(SHANGHAI).date().isoformat()
                        entry = result
                        cache[title] = entry
                        save_json(cache_path, cache)
                    else:
                        print(f"  《{title}》未匹配唯一版本，保留上次评分。")
                except (requests.RequestException, ValueError, KeyError) as error:
                    print(f"  《{title}》豆瓣查询失败，本轮停止联网，保留已有数据：{error}")
                    mode = "offline"
                    available = False
            subject_id = entry.get("id") or pinned
            fallback = bool(snapshot and not entry.get("id"))
            if fallback:
                entry = snapshot
            if not book.get("author") and entry.get("author"):
                book["author"] = entry["author"]
            details = {
                "url": subject_url(subject_id) if subject_id else None,
                "subject_title": entry.get("subject_title"),
                "rating": entry.get("rating"),
                "votes": entry.get("votes"),
                "checked_on": entry.get("checked_on"),
                "source": "网页索引" if fallback else ("豆瓣读书" if entry.get("id") else None),
            }
            if fallback and entry.get("source") == "手动补录":
                details["source"] = "手动补录"
            if snapshot.get("rating_scope") and snapshot.get("id") == (subject_id or None):
                details["rating_scope"] = snapshot["rating_scope"]
            if fallback and entry.get("source_url"):
                source_url = entry["source_url"]
                if entry.get("video_date"):
                    if not re.fullmatch(r"https://www\.bilibili\.com/video/BV[0-9A-Za-z]{10}/\?p=\d+&t=\d+", source_url):
                        raise ValueError("视频评分来源应为带时间戳的 B 站视频")
                    details["source"] = "视频快照"
                    details["video_date"] = entry["video_date"]
                elif not source_url.startswith((BASE + "/tag/", BASE + "/series/", BASE + "/author/", BASE + "/producers/")):
                    raise ValueError("评分来源应为豆瓣读书的标签、丛书、作者或出品方页面")
                details["source_url"] = source_url
            if fallback and entry.get("crawl_at_lookup"):
                details["crawl_at_lookup"] = entry["crawl_at_lookup"]
            if details["checked_on"] and details["rating"] is None:
                details["status"] = ("评价人数不足" if fallback else "暂无评分") if details["url"] else "未匹配"
            book["douban"] = details
    return available
