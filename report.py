import html
import json
import re
from collections import Counter
from urllib.parse import quote


from bili import read_json, save, save_json
from douban import enrich, normalize
from extract import ROOT, validate


def timestamp(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


def jump(video, segment):
    url = f"https://www.bilibili.com/video/{video['bvid']}/"
    if segment is None:
        return {"url": url, "label": "标题/简介"}
    page = segment["page"]
    second = int(segment["start"])
    prefix = f"P{page} " if len(video["pages"]) > 1 else ""
    return {"url": f"{url}?p={page}&t={second}", "label": prefix + timestamp(second)}


def format_text(value):
    text = html.escape(" ".join(value.split()), quote=False)
    for char in "\\|[]*_~\x60":
        text = text.replace(char, "\\" + char)
    return text


def link(location):
    return f"[{location['date']} · {location['label']}]({location['url']})"


def key_for(title):
    name = normalize(title)
    return re.sub(r"[·•・，,。:！？?!“”‘’「」《》—…_\-()、]", "", name) or name


def clip(video, segment):
    return {**jump(video, segment), "bvid": video["bvid"], "date": video["date"]}


def visual_items(path):
    cards = read_json(path)
    for frame, title in cards["frames"]:
        point = {"page": 1, "start": frame / cards["fps"]}
        note = cards.get("notes", {}).get(title, {})
        yield {
            "title": title, "author": "", "category": "其他与待分", "verdict": "未定",
            "reason": "书名出现在画面中，未见明确评价。", "rating": "", "uncertain": False,
            "quote": title, "mention": point, "evidence": point, "method": "画面核对", **note,
        }


def occurrences(video, directory, aliases, repairs):
    bvid = video["bvid"]
    entries = {}
    unresolved = []
    rejected = directory / "rejected.json"
    if rejected.exists():
        for record in read_json(rejected):
            entry = record["item"]
            fix = repairs.get(bvid, {}).get(entry["title"])
            if fix is None:
                unresolved.append(record)
            elif fix:
                item = validate(video, {"items": [{**entry, **fix}]}, aliases)[0]
                entries[item["key"]] = {**item, "method": "已核对"}
    for path, method in [(directory / "extracted.json", "自动提取"), (ROOT / "reviews" / (bvid + ".json"), "已核对")]:
        if path.exists():
            for item in validate(video, read_json(path), aliases):
                previous = entries.get(item["key"])
                if previous:
                    item["author"] = item["author"] or previous["author"]
                    if item["category"] == "其他与待分":
                        item["category"] = previous["category"]
                entries[item["key"]] = {**item, "method": method}
    visual = ROOT / "visual" / (bvid + ".json")
    if visual.exists():
        for item in visual_items(visual):
            entries.setdefault("".join(item["title"].split()).casefold(), item)
    return len(unresolved), sorted(entries.values(), key=lambda item: (
        (item["mention"] or {}).get("page", 0), (item["mention"] or {}).get("start", 0)
    ))


def excluded_source(video, overrides):
    if video["bvid"] in overrides:
        kind = overrides[video["bvid"]]
        return None if kind == "保留" else kind
    if video.get("intro_kind"):
        return video["intro_kind"]
    title = re.sub(r"\s+", "", video.get("title", ""))
    intro = "".join(s["text"] for s in video.get("segments", [])[:12])[:130]
    if (re.search(r"开箱|拆箱|拆快递|一口气拆|拆新书", title)
            or re.search(r"欢迎来到.{0,10}开箱时间|今天.{0,5}(?:来|一起)拆快递", intro)):
        return "开箱"
    if re.search(r"探店|书店探访|(?:逛|探访|打卡).{0,8}书店|书店巡礼", title):
        return "书店探店"
    if re.search(r"藏书(?:大?盘点|展示|分享|整理|收纳)|(?:盘点|整理|收纳|晒).{0,8}(?:藏书|书架|书柜)|"
                 r"(?:参观|逛).{0,8}书房|(?:书房|书架|书柜)(?:roomtour|展示|巡礼|收纳|大?整理|大?盘点|参观|tour)|"
                 r"我的.{0,5}书房$|书籍收纳", title, re.I):
        return "藏书盘点"
    if (not re.search(r"红榜|黑榜|避雷|推荐|TOP\s*\d+|十佳|测评|书评", title, re.I)
            and re.search(r"(?:年度|全年|一年|20\d\d年?).{0,12}(?:回顾|盘点|(?:阅读|读书)(?:总结|复盘))|"
                          r"(?:回顾|盘点).{0,8}(?:年度|全年|一年|20\d\d)", title)):
        return "年度阅读回顾"
    return None


def dedicated_review(item, title, overrides):
    # Older cached entries lack the reviewed flag. Overrides distinguish
    # mixed reviews from passing references, including passing praise.
    if title in overrides or "*" in overrides:
        return overrides.get(title, overrides.get("*"))
    return item.get("reviewed", item["verdict"] != "未定")


_XIONG = re.compile(
    r"(?:熊熊|雄熊|熊雄|雄雄|熊凶|熊萱|生兽)(?:打分|评分|平分)"
    r"(?:是|为|给到)?[，,:：\s]*([0-9零一二三四五六七八九十]+(?:[点.][0-9零一二三四五六七八九])?)"
    r"\s*分(?!钟|之|左右|上下|至|到|[-~～])"
)


def xiong_rating(video, item, frame):
    """Prefer a manually located rating card over a transcript segment."""
    if frame is not None:
        score = frame["score"]
        point = {"start": frame["start"], "page": frame.get("page", 1)}
        if (type(score) not in (int, float) or not 0 <= score <= 10 or point["start"] < 0
                or not 1 <= point["page"] <= len(video["pages"])):
            raise ValueError(f"{video['bvid']} 熊熊评分或时间点有误")
        return {"score": score, "source": clip(video, point), "method": "画面核对",
                **({"scope": frame["scope"]} if frame.get("scope") else {})}

    if item.get("spoken_score"):
        return item["spoken_score"]
    quote = item.get("xiong_quote", "").strip()
    if quote:
        # The quoted words must actually be present at the declared time.
        point = next((s for s in video.get("segments", []) if s["id"] == item.get("xiong_id")), None)
        if not point or quote not in point["text"] or len(quote) > 48:
            return None
        if not any(m.group(0) in quote for m in _XIONG.finditer(point["text"])):
            return None
        text = quote
    else:
        # Older extracts do not have a rating segment. Only accept a label
        # immediately after this title, optionally preceded by a Douban score.
        point = item.get("mention")
        raw = item.get("raw_title") or item["title"]
        text = (point or {}).get("text", "")
        if not raw or text.count(raw) != 1:
            return None
        text = text.split(raw, 1)[1]
        text = re.sub(r"^[》、，,。:\s：]*(?:豆瓣评分[：:\s]*\d+(?:[点.]\d+)?分[，,。\s]*)?", "", text)
        leading = _XIONG.match(text)
        if not leading:
            return None
        text = leading.group(0)
    matches = list(_XIONG.finditer(text))
    if len(matches) != 1:
        return None
    value = matches[0].group(1).replace("十", "10").translate(str.maketrans("零一二三四五六七八九点", "0123456789."))
    if not re.fullmatch(r"(?:10|[0-9])(?:\.[0-9])?", value) or float(value) > 10:
        return None
    return {"score": float(value), "source": clip(video, point), "method": "口播",
            "quote": matches[0].group(0)}


def summarize(videos, corrections, stats=None):
    books = {}
    excluded = Counter()
    first_excluded = {}
    rules = read_json(ROOT / "source_rules.json")
    metadata = read_json(ROOT / "metadata.json")
    frames = read_json(ROOT / "xiong_ratings.json")
    homonyms = set(metadata["homonyms"])
    for video in sorted(videos, key=lambda video: (video["date"], video.get("pubdate", 0))):
        local = corrections.get(video["bvid"], {})
        kind = excluded_source(video, rules["sources"])
        if kind:
            excluded[kind] += 1
        reviews = rules["reviews"].get(video["bvid"], {})
        video_scores = frames.get(video["bvid"], {})
        for item in video["items"]:
            original = item["title"]
            title = local.get(original, corrections.get("*", {}).get(original, original))
            if not title:
                continue
            author = item["author"]
            if title in homonyms and author:
                author = {"厌返": "燕返"}.get(author, author)
                title = f"{title}（{author}）"
            author = metadata["authors"].get(title, author)
            key = key_for(title)
            if kind:
                if key not in books:
                    first_excluded.setdefault(key, kind)
                continue
            if key in first_excluded and not dedicated_review(item, title, reviews):
                continue
            uncertain = item["uncertain"] and original not in local and original not in corrections.get("*", {})
            if title in homonyms or title in metadata.get("unverified", ()):
                uncertain = True
            if key not in books:
                books[key] = {
                    "title": title, "author": "", "category": "其他与待分",
                    "first": clip(video, item["mention"]), "first_method": item["method"],
                    "uncertain": uncertain, "verdict": "未定", "xiong_rating": None,
                }
            book = books[key]
            # A later top-ten review can supply a score without replacing
            # the first mention, original opinion, or Douban information.
            if not uncertain and book["xiong_rating"] is None:
                book["xiong_rating"] = xiong_rating(video, item, video_scores.get(title))
            if book["uncertain"] and not uncertain:
                book["title"] = title
                book["uncertain"] = False
            if not book["author"] and not uncertain:
                book["author"] = author
            if book["category"] == "其他与待分" and not uncertain:
                book["category"] = item["category"] or "其他与待分"
            if "evidence" not in book or (book["verdict"] == "未定" and item["verdict"] != "未定" and not uncertain):
                book.update({
                    "verdict": "未定" if uncertain else item["verdict"],
                    "rating": item["rating"], "reason": item["reason"], "quote": item["quote"],
                    "evidence": clip(video, item["evidence"]), "method": item["method"],
                })
    for book in books.values():
        book["category"] = metadata.get("categories", {}).get(book["title"], book["category"])
        other_titles = metadata.get("alternate_titles", {}).get(book["title"])
        if other_titles:
            book["alternate_titles"] = other_titles
        search_aliases = metadata.get("search_aliases", {}).get(book["title"])
        if search_aliases:
            book["search_aliases"] = search_aliases
        if not book["uncertain"]:
            book["reason"] = re.sub(r"[，；](?:具体)?书名(?:存疑|尚待确认|待核|疑似有误)。", "。", book["reason"])
        name = book["title"].split("（", 1)[0]
        if name in homonyms:
            book["work_title"] = name
        if not book["uncertain"] and book["verdict"] == "未定":
            reason = re.sub(r"[，；、](?:书名|原书名|名称|转写|作者及书名|书名及作者)[^。]*(?:存疑|不明|有误|不清|待核|难以确认|不确定)[^。]*。", "。", book["reason"])
            book["reason"] = reason
        if book["uncertain"] or book["verdict"] == "未定":
            book["board"] = "待判"
        else:
            book["board"] = "红榜" if book["verdict"] == "推荐" else "黑榜"
        if book["xiong_rating"]:
            # Retain legacy rating text in JSON, but do not print a bare
            # numeric score twice next to the same verdict.
            match = re.fullmatch(r"(?:熊熊(?:打分|评分)\s*)?(\d+(?:\.\d+)?)分", book["rating"])
            if match and float(match.group(1)) == book["xiong_rating"]["score"]:
                book["rating_in_verdict"] = False
    if stats is not None:
        stats.update({
            "excluded_videos": dict(excluded),
            "eligible_videos": len(videos) - sum(excluded.values()),
            "omitted_books": len(first_excluded.keys() - books.keys()),
            "later_reviewed_books": sum(key in books for key in first_excluded),
        })
    return list(books.values())


def book_cells(book):
    title = f"《{format_text(book.get('work_title', book['title']))}》"
    if book["author"]:
        title += f" · {format_text(book['author'])}"
    if book.get("alternate_titles"):
        title += "（又名 " + format_text("、".join(book["alternate_titles"])) + "）"
    info = book["douban"]
    if not info or not info["url"]:
        label = "书名待核" if book["uncertain"] else "待匹配"
        query = book['work_title'] + " " + book['author'] if 'work_title' in book else book["title"]
        url = "https://search.douban.com/book/subject_search?search_text=" + quote(query, safe="")
        if info and info.get("source") == "手动补录" and info["rating"] is not None:
            return f"[{title}]({url}) | {info['rating']:.1f}"
        if info and info.get("source_url") and info["rating"] is not None:
            label = "视频快照 " + info["video_date"] if info.get("video_date") else "索引"
            voters = f"（{info['votes']:,} 人）" if info.get("votes") is not None else ""
            return f"[{title}]({url}) | [{info['rating']:.1f}{voters} · {label}]({info['source_url']})"
        return f"{title} | [{label} · 搜索]({url})"
    if info["rating"] is None:
        score = info.get("status", "待查询")
    else:
        score = f"{info['rating']:.1f}"
        if info.get("rating_scope"):
            score += f"（{info['rating_scope']}）"
        if info["votes"] is not None:
            score += f"（{info['votes']:,} 人）"
        if info.get("source") == "视频快照":
            score = f"[{score} · 视频快照 {info['video_date']}]({info['source_url']})"
        elif info.get("source") == "网页索引":
            score += " · 索引"
            if info.get("source_url"):
                score = f"[{score}]({info['source_url']})"
    return f"[{title}]({info['url']}) | {score}"


def render(books, videos, pending, rejected, stats):
    authors = "、".join(dict.fromkeys(video["up"] for video in videos))
    counts = Counter(book["board"] for book in books)
    ratings = [book["douban"] for book in books if book["douban"] and book["douban"]["rating"] is not None]
    dates = sorted({item["checked_on"] for item in ratings})
    checked = " 至 ".join(dict.fromkeys([dates[0], dates[-1]])) if dates else "暂无数据"
    lines = [
        f"# {format_text(authors) or '推理阅读'} · 阅读红黑榜", "",
        f"**红榜 {counts['红榜']} 本　·　黑榜 {counts['黑榜']} 本　·　待判 {counts['待判']} 本**", "",
        f"已处理 {len(videos)}/{len(videos) + len(pending)} 条投稿，去重后 {len(books)} 条书目，"
        f"其中 {sum(book['uncertain'] for book in books)} 个书名待核。另有 {rejected} 条提取结果未通过原文校验。", "",
        f"排除开箱、藏书盘点、年度阅读回顾和书店探店后，保留 {stats['eligible_videos']} 条投稿。"
        f"最早在这四类视频出现的书，仅收录后来有专门书评的 {stats['later_reviewed_books']} 本，出处从第一次专门评价算起。"
        "月度复盘和逐本点评的年度红黑榜保留。", "",
        "每本书只列一次。首次收录时未表态的，沿用首次收录出处，取后来第一次明确评价。"
        "红榜含推荐和明确高评，黑榜区分明确劝退和个人不喜欢。仅提及、态度不明或书名待核的列在附录。", "",
        f"已记录 {sum(bool(book['author']) for book in books)} 本书的作者和 {len(ratings)} 个豆瓣评分（10 分制，括号内为评价人数，最近核对时间 {checked}）。"
        "索引快照可能早于核对日。视频快照为视频画面中的历史豆瓣评分，日期为视频发布日期，点击分数可查看原片段。"
        "书名链接到对应版本，缺少详情页时提供豆瓣搜索。豆瓣评分不决定红黑榜。", "",
        f"其中 {sum(bool(b.get('xiong_rating')) for b in books)} 本有熊熊评分。点击分数可回看 UP 主打分的片段。"
        "只收录明确标注为熊熊评分或熊熊打分的 10 分制总分，两册合评共享同一个分数。", "",
        "时间链接跳到对应转写片段或画面。书名与判断来自自动提取和部分人工核对，可能有误。", "",
    ]
    for board in ("红榜", "黑榜", "待判"):
        label = "附录 · 待判" if board == "待判" else board
        lines += [f"## {label} · {counts[board]} 本", ""]
        groups = {}
        for book in books:
            if book["board"] == board:
                category = "书名待核" if book["uncertain"] else book["category"]
                if board == "待判" and not book["uncertain"]:
                    category = "只提及或观点不明"
                groups.setdefault(category, []).append(book)
        for category, members in sorted(groups.items(), key=lambda pair: -len(pair[1])):
            lines += [f"### {format_text(category)} · {len(members)} 本", ""]
            with_scores = any(b.get("xiong_rating") for b in members)
            columns = ["书名", "豆瓣评分"] + (["熊熊评分"] if with_scores else [])
            columns += (["首次收录", "备注"] if board == "待判" else
                        ["UP 主判断", "理由", "首次收录", "评价依据"])
            lines += ["| " + " | ".join(columns) + " |",
                      "| " + " | ".join("---:" if c.endswith("评分") else ":---" for c in columns) + " |"]
            for book in members:
                cells = book_cells(book)
                if with_scores:
                    personal = book.get("xiong_rating")
                    if personal:
                        scope = " · " + format_text(personal["scope"]) if personal.get("scope") else ""
                        cells += f" | [{personal['score']:.1f}{scope}]({personal['source']['url']})"
                    else:
                        cells += " | —"
                first = link(book["first"])
                reason = format_text(book["reason"])
                if board == "待判":
                    lines.append(f"| {cells} | {first} | {reason} |")
                else:
                    verdict = book["verdict"]
                    if book["rating"] and book.get("rating_in_verdict", True):
                        verdict += " · " + format_text(book["rating"])
                    basis = link(book["evidence"])
                    lines.append(f"| {cells} | {verdict} | {reason} | {first} | {basis} |")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def compact_video(video):
    """Store the inputs to aggregation without publishing transcripts or prompts."""
    record = {k: video[k] for k in ("bvid", "title", "mid", "up", "date", "pubdate") if k in video}
    record["pages"] = [{k: page[k] for k in ("page", "duration", "source") if k in page}
                       for page in video["pages"]]
    kind = excluded_source(video, {})
    if kind and not excluded_source({"bvid": video["bvid"], "title": video["title"]}, {}):
        record["intro_kind"] = kind
    record["items"] = []
    for item in video["items"]:
        row = {k: item[k] for k in ("title", "author", "category", "uncertain", "reviewed",
                                   "verdict", "rating", "reason", "quote", "method") if k in item}
        for key in ("mention", "evidence"):
            pos = item[key]
            row[key] = {"page": pos["page"], "start": pos["start"]} if pos else None
        score = xiong_rating(video, item, None)
        if score:
            row["spoken_score"] = score
        record["items"].append(row)
    return record


def library_path(bvid):
    return ROOT / "data" / "library" / (bvid + ".json")


def read_videos():
    data = ROOT / "data"
    aliases = read_json(ROOT / "aliases.json")
    repairs = read_json(ROOT / "repairs.json")
    videos, pending, rejected = [], {}, 0
    directories = {folder.name: folder for folder in data.glob("BV*") if folder.is_dir()}
    for file in (data / "library").glob("BV*.json"):
        directories.setdefault(file.stem, data / file.stem)
    manifest = data / "author-207610257.txt"
    if manifest.exists():
        for bvid in manifest.read_text(encoding="utf-8-sig").splitlines():
            directories.setdefault(bvid, data / bvid)
    for bvid, folder in sorted(directories.items(), key=lambda pair: pair[0].casefold()):
        transcript = folder / "transcript.json"
        visual = ROOT / "visual" / (bvid + ".json")
        review = ROOT / "reviews" / (bvid + ".json")
        archive = library_path(bvid)
        if archive.is_file() and (not transcript.exists() or
                                  not any(p.exists() for p in (folder / "extracted.json", review, visual))):
            video = read_json(archive)
            if video["bvid"] != bvid or video["mid"] != 207610257 or not isinstance(video["items"], list):
                raise ValueError(f"书评归档与投稿不匹配：{bvid}")
            videos.append(video)
            continue
        if not transcript.exists():
            pending[bvid] = "转写未完成"
            continue
        if not any(path.exists() for path in (folder / "extracted.json", review, visual)):
            pending[bvid] = "等待提取"
            continue
        try:
            video = read_json(transcript)
            if video["bvid"] != bvid:
                raise ValueError("转写与文件夹不匹配")
            error_count, video["items"] = occurrences(video, folder, aliases, repairs)
            rejected += error_count
            videos.append(video)
        except (KeyError, ValueError, TypeError) as error:
            pending[bvid] = f"请核对：{error}"
    return videos, pending, rejected


def report(douban_mode="offline"):
    videos, pending, rejected = read_videos()
    stats = {}
    books = summarize(videos, read_json(ROOT / "corrections.json"), stats)
    enrich(ROOT, books, douban_mode)
    out = ROOT / "reports"
    save(out / "booklist.md", render(books, videos, pending, rejected, stats))
    data = {
        "processed": len(videos), "pending": pending, "rejected": rejected,
        "source_filter": stats,
        "coverage": {
            "from": min((v["date"] for v in videos), default=None),
            "through": max((v["date"] for v in videos), default=None),
        },
        "counts": dict(Counter(book["board"] for book in books)), "books": books,
    }
    save_json(out / "booklist.json", data)
    template = (ROOT / "reader.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    save(out / "booklist.html", template.replace("__DATASET__", payload))
    print(f"已分析 {len(videos)} 条，筛选后保留 {stats['eligible_videos']} 条投稿，"
          f"汇总 {len(books)} 本，待处理 {len(pending)} 条 → {out / 'booklist.md'}")
    for bvid, reason in pending.items():
        if reason.startswith("请核对"):
            print(f"  {bvid} {reason}")
    return pending
