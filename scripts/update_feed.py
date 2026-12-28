#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""안다미로 티스토리 아카이브(tistory-hub) 갱신 스크립트.

티스토리 블로그(fintech-andamiro)의 RSS·sitemap.xml을 읽어 전체 글을 파악하고,
아직 상세 정보를 모으지 못한 글(또는 오래되어 다시 읽을 글)은 글 페이지에서
제목·발행시각·카테고리·요약·태그·대표 이미지를 보완한 뒤,
기존 posts.json과 병합(최신순 정렬)하여 index.html·sitemap.xml·robots.txt를 만든다.

- 파이썬 표준 라이브러리만 사용한다.
- 결과물은 입력이 같으면 매번 같은 내용으로 생성된다(불필요한 커밋 방지).

사용법:
    python3 scripts/update_feed.py
"""

from __future__ import annotations

import email.utils
import html
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

# --------------------------------------------------------------------------
# 설정
# --------------------------------------------------------------------------
BLOG_ID = "fintech-andamiro"
BLOG_NAME = "안다미로의 머니 노트"
BLOG_URL = f"https://fintech-andamiro.tistory.com"
RSS_URL = f"{BLOG_URL}/rss"
BLOG_SITEMAP_URL = f"{BLOG_URL}/sitemap.xml"
POST_URL = BLOG_URL + "/{post_id}"

SITE_URL = "https://andamiro789-wq.github.io/tistory-hub/"
SITE_TITLE = "안다미로의 머니 노트 아카이브 | 주식·ETF·세금·지원금·청약·생활금융"
SITE_NAME = "안다미로의 머니 노트 아카이브"
SITE_DESCRIPTION = (
    "안다미로의 티스토리 블로그 '안다미로의 머니 노트' 글 목록입니다. "
    "주식·ETF·경제, 연말정산·지원금·세금, 부동산·청약·대출, 생활금융·절약·보험, "
    "AI·디지털 활용법 등 돈 되는 정보를 제목·요약·원문 링크로 모았습니다."
)

# 구글 서치 콘솔의 'HTML 태그' 인증을 쓰려면 content 값을 여기에 넣는다.
# (기본은 루트에 둔 google*.html 확인 파일 방식)
GOOGLE_SITE_VERIFICATION = ""

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 AndamiroTistoryHub/1.0"
)
KST = timezone(timedelta(hours=9))

SUMMARY_LEN = 150            # 요약 최대 길이(글자)
MAX_DETAIL_FETCH = 120       # 한 번 실행에서 글 페이지를 읽을 최대 개수
REFRESH_BEFORE_DAYS = 3      # 대표 이미지 서명 만료가 이만큼 남으면 다시 읽는다
FETCH_DELAY = 0.25           # 요청 간격(초)
HTTP_TIMEOUT = 25
HTTP_RETRIES = 3

ROOT = Path(__file__).resolve().parent.parent
POSTS_PATH = ROOT / "posts.json"
INDEX_PATH = ROOT / "index.html"
SITEMAP_PATH = ROOT / "sitemap.xml"
ROBOTS_PATH = ROOT / "robots.txt"

FIELD_ORDER = [
    "post_id",
    "title",
    "url",
    "published",
    "date",
    "modified",
    "category",
    "summary",
    "tags",
    "thumbnail",
    "thumbnail_expires",
]


# --------------------------------------------------------------------------
# 네트워크
# --------------------------------------------------------------------------
def http_get(url: str) -> bytes:
    """GET 요청 후 본문 바이트를 돌려준다. 실패하면 몇 번 다시 시도한다."""
    last_err: Exception | None = None
    for attempt in range(HTTP_RETRIES):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/xml,text/xml,text/html,*/*",
                    "Accept-Language": "ko-KR,ko;q=0.9",
                },
            )
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return resp.read()
        except Exception as err:  # noqa: BLE001 - 재시도 후 마지막 오류를 올린다
            last_err = err
            if attempt + 1 < HTTP_RETRIES:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET 실패: {url} ({last_err})")


# --------------------------------------------------------------------------
# 문자열 정리
# --------------------------------------------------------------------------
def strip_html(raw: str) -> str:
    """HTML 태그를 지우고 공백을 정리한다. 문단 경계는 공백으로 남긴다."""
    text = raw or ""
    text = re.sub(r"<img\b[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(
        r"</?(p|div|li|ul|ol|blockquote|figure|figcaption|h[1-6]|tr|td|table)\b[^>]*>",
        " ",
        text,
        flags=re.I,
    )
    # 인라인 태그(strong, span, a 등)는 글자 사이에 공백을 넣지 않고 지운다.
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[\u200b-\u200d\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_title(raw: str) -> str:
    text = strip_html(raw)
    return text.strip(" \"'")


def clean_category(raw: str) -> str:
    text = strip_html(raw)
    return text.split("#")[0].strip()


def truncate(text: str, limit: int = SUMMARY_LEN) -> str:
    """문장 경계를 우선해 limit 글자 내외로 자른다."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # 1) 문장 끝(. ! ?)이 앞쪽에 있으면 거기서 자른다.
    ends = [cut.rfind(mark) for mark in (". ", "? ", "! ", "다. ")]
    idx = max(ends)
    if idx >= int(limit * 0.55):
        head = cut[: idx + 1].strip()
        head = re.sub(r"(\s*(?:\d+[.)]|\(\d+\)|[·•▶■\-–—]))+$", "", head).strip()
        if head.endswith((".", "!", "?")):
            return head
        if head:
            return head + "…"
    # 2) 아니면 단어 경계에서 자른다.
    space = cut.rfind(" ")
    if space >= int(limit * 0.7):
        cut = cut[:space]
    cut = cut.rstrip(" ,;:·-")
    cut = re.sub(r"\s*\d+[.)]$", "", cut).strip()
    return cut + "…"


def make_summary(raw: str, limit: int = SUMMARY_LEN) -> str:
    text = strip_html(raw)
    text = re.sub(r"^[^\w가-힣]+", "", text).strip()
    cut_by_source = bool(re.search(r"(?:\.{2,}|…)\s*$", text))
    text = re.sub(r"(?:\.{2,}|…)", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+\d{1,2}$", "", text).strip()
    out = truncate(text, limit)
    if cut_by_source and out and not out.endswith((".", "!", "?", "…")):
        out = out.rstrip(" ,;:·-") + "…"
    return out


def first_paragraph_summary(raw_html: str, limit: int = SUMMARY_LEN) -> str:
    """본문 HTML에서 첫 문단을 뽑아 요약으로 쓴다. 없으면 전체 텍스트에서 자른다."""
    for m in re.finditer(r"<p\b[^>]*>(.*?)</p>", raw_html or "", flags=re.I | re.S):
        text = strip_html(m.group(1))
        if len(re.sub(r"\W", "", text)) >= 15:
            return make_summary(text, limit)
    return make_summary(strip_html(raw_html), limit)


def extract_image(raw: str) -> str:
    m = re.search(r"<img\b[^>]+src=[\"']([^\"']+)[\"']", raw or "", flags=re.I)
    return html.unescape(m.group(1)).strip() if m else ""


def thumb_expiry(url: str) -> str:
    """카카오 CDN 서명 URL의 expires(유닉스 시각)를 ISO 문자열로 돌려준다."""
    if not url:
        return ""
    text = url
    # fname=... 안에 인코딩된 expires%3D1234567890 이 있을 수 있다.
    decoded = urllib.parse.unquote(text)
    m = re.search(r"expires(?:=|%3D)(\d{9,11})", decoded)
    if not m:
        return ""
    try:
        ts = int(m.group(1))
        return datetime.fromtimestamp(ts, tz=KST).isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return ""


def expiry_soon(iso: str, days: int = REFRESH_BEFORE_DAYS) -> bool:
    """서명 만료가 days일 안이거나 이미 지났으면 True. 값이 없으면 True."""
    if not iso:
        return True
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt <= datetime.now(KST) + timedelta(days=days)
    except Exception:  # noqa: BLE001
        return True


def normalize_post(post: dict) -> dict:
    out = {}
    for key in FIELD_ORDER:
        if key == "tags":
            value = post.get("tags") or []
            if isinstance(value, str):
                value = [t.strip() for t in value.split(",") if t.strip()]
            out[key] = [str(t).strip() for t in value if str(t).strip()]
        else:
            out[key] = str(post.get(key) or "")
    out["post_id"] = str(out["post_id"]).strip()
    if not out["post_id"] and out["url"]:
        m = re.search(r"/(\d+)/?$", out["url"])
        if m:
            out["post_id"] = m.group(1)
    if not out["url"] and out["post_id"]:
        out["url"] = POST_URL.format(post_id=out["post_id"])
    return out


# --------------------------------------------------------------------------
# 수집: RSS (최신 10개)
# --------------------------------------------------------------------------
def parse_rss(xml_bytes: bytes) -> tuple[str, list[dict]]:
    root = ET.fromstring(xml_bytes)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS에 channel 이 없습니다")
    channel_title = (channel.findtext("title") or "").strip()

    posts: list[dict] = []
    for item in channel.findall("item"):
        title = clean_title(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or "").strip()
        m = re.search(r"/(\d+)(?:[/?#].*)?$", guid) or re.search(r"/(\d+)(?:[/?#].*)?$", link)
        if not m:
            continue
        post_id = m.group(1)
        desc = item.findtext("description") or ""
        pub = (item.findtext("pubDate") or "").strip()
        try:
            dt = email.utils.parsedate_to_datetime(pub)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=KST)
            dt = dt.astimezone(KST)
            published = dt.isoformat(timespec="seconds")
            date = dt.date().isoformat()
        except Exception:  # noqa: BLE001
            published, date = "", ""

        cats = [clean_category(c.text or "") for c in item.findall("category")]
        cats = [c for c in cats if c]
        category = cats[0] if cats else ""
        tags = cats[1:] if len(cats) > 1 else []
        image = extract_image(desc)
        posts.append(
            normalize_post(
                {
                    "post_id": post_id,
                    "title": title,
                    "url": POST_URL.format(post_id=post_id),
                    "published": published,
                    "date": date,
                    "category": category,
                    "summary": first_paragraph_summary(desc),
                    "tags": tags,
                    "thumbnail": image,
                    "thumbnail_expires": thumb_expiry(image),
                }
            )
        )
    return channel_title, posts


# --------------------------------------------------------------------------
# 수집: sitemap (전체 글 번호)
# --------------------------------------------------------------------------
def parse_sitemap(xml_bytes: bytes) -> list[str]:
    root = ET.fromstring(xml_bytes)
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    ids: list[str] = []
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag != "loc" or not node.text:
            continue
        m = re.match(r"https?://[^/]+/(\d+)/?$", node.text.strip())
        if m:
            ids.append(m.group(1))
    # 중복 제거(순서 유지)
    return list(dict.fromkeys(ids))


# --------------------------------------------------------------------------
# 수집: 글 상세 페이지
# --------------------------------------------------------------------------
def meta_content(raw: str, prop: str) -> str:
    pat = re.escape(prop)
    m = re.search(
        r'<meta\b[^>]*property=["\']' + pat + r'["\'][^>]*content=["\']([^"\']*)["\']',
        raw,
        flags=re.I,
    ) or re.search(
        r'<meta\b[^>]*content=["\']([^"\']*)["\'][^>]*property=["\']' + pat + r'["\']',
        raw,
        flags=re.I,
    ) or re.search(
        r'<meta\b[^>]*name=["\']' + pat + r'["\'][^>]*content=["\']([^"\']*)["\']',
        raw,
        flags=re.I,
    )
    return html.unescape(m.group(1)).strip() if m else ""


def meta_name_content(raw: str, name: str) -> str:
    pat = re.escape(name)
    m = re.search(
        r'<meta\b[^>]*name=["\']' + pat + r'["\'][^>]*content=["\']([^"\']*)["\']',
        raw,
        flags=re.I,
    ) or re.search(
        r'<meta\b[^>]*content=["\']([^"\']*)["\'][^>]*name=["\']' + pat + r'["\']',
        raw,
        flags=re.I,
    )
    return html.unescape(m.group(1)).strip() if m else ""


def fetch_detail(post_id: str) -> dict | None:
    try:
        raw = http_get(POST_URL.format(post_id=post_id)).decode("utf-8", "replace")
    except Exception as err:  # noqa: BLE001
        print(f"  ! 상세 수집 실패 {post_id}: {err}")
        return None

    detail: dict = {}
    title = clean_title(meta_content(raw, "og:title") or meta_name_content(raw, "twitter:title"))
    if not title:
        mt = re.search(r"<title>(.*?)</title>", raw, flags=re.S)
        if mt:
            title = clean_title(mt.group(1)).split(" :: ")[0]
    if title:
        detail["title"] = title

    published = meta_content(raw, "article:published_time")
    if published:
        try:
            dt = datetime.fromisoformat(published).astimezone(KST)
            detail["published"] = dt.isoformat(timespec="seconds")
            detail["date"] = dt.date().isoformat()
        except Exception:  # noqa: BLE001
            pass
    if not detail.get("published"):
        m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', raw)
        if m:
            try:
                dt = datetime.fromisoformat(m.group(1)).astimezone(KST)
                detail["published"] = dt.isoformat(timespec="seconds")
                detail["date"] = dt.date().isoformat()
            except Exception:  # noqa: BLE001
                pass
    modified = meta_content(raw, "article:modified_time")
    if modified:
        try:
            detail["modified"] = datetime.fromisoformat(modified).astimezone(KST).isoformat(
                timespec="seconds"
            )
        except Exception:  # noqa: BLE001
            detail["modified"] = modified

    # 카테고리
    m = re.search(r'"categoryLabel"\s*:\s*"([^"]+)"', raw) or re.search(
        r'"categoryLabel"\s*:\s*"((?:\\.|[^"\\])+)"', raw
    )
    if m:
        try:
            cat = json.loads('"' + m.group(1) + '"')
        except Exception:  # noqa: BLE001
            cat = m.group(1)
        cat = clean_category(html.unescape(cat))
        if cat:
            detail["category"] = cat

    # 태그 (본문 하단 article-tag 영역)
    tags: list[str] = []
    mt = re.search(
        r'<div class="article-tag">.*?<div class="box-tag">(.*?)</div>', raw, flags=re.S
    )
    if mt:
        for a in re.finditer(r'<a\b[^>]*rel="tag"[^>]*>(.*?)</a>', mt.group(1), flags=re.S | re.I):
            t = strip_html(a.group(1)).strip(" ,")
            if t:
                tags.append(t)
    if tags:
        detail["tags"] = list(dict.fromkeys(tags))

    # 대표 이미지 (티스토리 기본 오픈그래프 이미지는 대표 이미지로 쓰지 않는다)
    image = meta_content(raw, "og:image") or meta_name_content(raw, "twitter:image")
    if image and "tistory_admin/static/images/openGraph/opengraph.png" in urllib.parse.unquote(image):
        image = ""
    detail["thumbnail"] = image
    detail["thumbnail_expires"] = thumb_expiry(image) if image else ""

    # 요약: 본문 첫 문단 우선, 없으면 og:description
    summary = ""
    mb = re.search(r'<div class="tt_article_useless_p_margin[^"]*"[^>]*>', raw)
    if mb:
        start = mb.end()
        end = raw.find("article-footer", start)
        body = raw[start:end] if end != -1 else raw[start : start + 20000]
        summary = first_paragraph_summary(body)
    if not summary or len(summary) < 20:
        desc = meta_content(raw, "og:description") or meta_name_content(raw, "description")
        if desc:
            summary = make_summary(desc)
    if summary:
        detail["summary"] = summary
    return detail


# --------------------------------------------------------------------------
# 기존 데이터 불러오기·병합
# --------------------------------------------------------------------------
def load_existing() -> dict[str, dict]:
    if not POSTS_PATH.exists():
        return {}
    try:
        data = json.loads(POSTS_PATH.read_text(encoding="utf-8"))
    except Exception as err:  # noqa: BLE001
        print(f"! posts.json 을 읽지 못했습니다({err}). 빈 목록에서 시작합니다.")
        return {}
    items = data.get("posts", []) if isinstance(data, dict) else data
    out: dict[str, dict] = {}
    for post in items:
        if isinstance(post, dict) and post.get("post_id"):
            p = normalize_post(post)
            out[p["post_id"]] = p
    return out


def merge_into(base: dict, extra: dict, keys: tuple[str, ...]) -> dict:
    merged = dict(base)
    for key in keys:
        if extra.get(key):
            merged[key] = extra[key]
    if not merged.get("tags"):
        merged["tags"] = []
    return normalize_post(merged)


# --------------------------------------------------------------------------
# 출력: posts.json / index.html / sitemap.xml / robots.txt
# --------------------------------------------------------------------------
def fmt_date(date_str: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", date_str or "")
    if not m:
        return date_str or ""
    return f"{m.group(1)}. {int(m.group(2))}. {int(m.group(3))}."


def build_index_html(posts: list[dict]) -> str:
    e = lambda s: html.escape(str(s or ""), quote=True)  # noqa: E731
    total = len(posts)
    latest = posts[0]["published"] if posts else ""
    latest_date = posts[0]["date"] if posts else ""

    cat_counts: dict[str, int] = {}
    for p in posts:
        cat = p["category"] or "미분류"
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
    categories = sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))

    chips = [f'<button type="button" class="chip is-active" data-cat="" aria-pressed="true">전체 <span>{total}</span></button>']
    for cat, cnt in categories:
        chips.append(
            f'<button type="button" class="chip" data-cat="{e(cat)}" aria-pressed="false">'
            f"{e(cat)} <span>{cnt}</span></button>"
        )

    cards = []
    ld_posts = []
    for p in posts:
        url = p["url"]
        title = p["title"]
        cat = p["category"] or "미분류"
        search_blob = " ".join([title, p["summary"], cat, " ".join(p["tags"])]).lower()
        thumb_html = ""
        if p["thumbnail"]:
            thumb_html = (
                f'<a class="thumb" href="{e(url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
                f'<img src="{e(p["thumbnail"])}" alt="" loading="lazy" decoding="async" '
                f'referrerpolicy="no-referrer" onerror="this.parentElement.remove()"></a>'
            )
        tags_html = ""
        if p["tags"]:
            tags_html = (
                '<p class="tags">'
                + " ".join(f"<span>#{e(t)}</span>" for t in p["tags"][:6])
                + "</p>"
            )
        cards.append(
            f'<article class="card" data-cat="{e(cat)}" data-search="{e(search_blob)}">'
            f"{thumb_html}"
            '<div class="card-body">'
            f'<div class="meta"><span class="badge">{e(cat)}</span>'
            f'<time datetime="{e(p["published"] or p["date"])}">{e(fmt_date(p["date"]))}</time></div>'
            f'<h2 class="title"><a href="{e(url)}" target="_blank" rel="noopener">{e(title)}</a></h2>'
            f'<p class="summary">{e(p["summary"])}</p>'
            f"{tags_html}"
            f'<p class="more"><a href="{e(url)}" target="_blank" rel="noopener" '
            f'aria-label="{e(title)} 티스토리 원문 보기">티스토리에서 보기 →</a></p>'
            "</div></article>"
        )

        ld_item = {
            "@type": "BlogPosting",
            "headline": title,
            "url": url,
            "datePublished": p["published"] or p["date"],
            "dateModified": p["modified"] or None,
            "articleSection": cat,
            "description": p["summary"],
            "keywords": ", ".join(p["tags"]) if p["tags"] else None,
            "image": p["thumbnail"] or None,
        }
        ld_posts.append({k: v for k, v in ld_item.items() if v})

    jsonld = {
        "@context": "https://schema.org",
        "@type": "Blog",
        "name": SITE_NAME,
        "url": SITE_URL,
        "description": SITE_DESCRIPTION,
        "inLanguage": "ko-KR",
        "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": SITE_URL},
        "blogPost": ld_posts,
    }
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )

    verification_meta = ""
    if GOOGLE_SITE_VERIFICATION:
        verification_meta = (
            f'<meta name="google-site-verification" content="{e(GOOGLE_SITE_VERIFICATION)}">\n'
        )

    latest_iso = f'<time datetime="{e(latest)}">{e(fmt_date(latest_date))}</time>' if latest else ""

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(SITE_TITLE)}</title>
<meta name="description" content="{e(SITE_DESCRIPTION)}">
<meta name="robots" content="index, follow">
{verification_meta}<link rel="canonical" href="{e(SITE_URL)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{e(SITE_NAME)}">
<meta property="og:title" content="{e(SITE_TITLE)}">
<meta property="og:description" content="{e(SITE_DESCRIPTION)}">
<meta property="og:url" content="{e(SITE_URL)}">
<meta property="og:locale" content="ko_KR">
<meta name="twitter:card" content="summary">
<link rel="alternate" type="application/rss+xml" title="{e(BLOG_NAME)} RSS" href="{e(RSS_URL)}">
<link rel="sitemap" type="application/xml" href="{e(SITE_URL)}sitemap.xml">
<script type="application/ld+json">{jsonld_text}</script>
<style>
:root {{
  --bg: #f6f5f3;
  --surface: #ffffff;
  --ink: #1c1a18;
  --muted: #6a625b;
  --line: #e7e2dc;
  --accent: #e8501e;
  --accent-ink: #b93a10;
  --accent-soft: #fdeee7;
  --hero-from: #2a1a12;
  --hero-to: #6b2c12;
  --shadow: 0 1px 2px rgba(16, 24, 40, .05), 0 4px 14px rgba(16, 24, 40, .06);
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #121110;
    --surface: #1c1a18;
    --ink: #efe9e3;
    --muted: #a89e95;
    --line: #302b27;
    --accent: #ff7a45;
    --accent-ink: #ffa27a;
    --accent-soft: #33211a;
    --hero-from: #1b110c;
    --hero-to: #47200f;
    --shadow: 0 1px 2px rgba(0, 0, 0, .4), 0 4px 14px rgba(0, 0, 0, .35);
  }}
}}
* {{ box-sizing: border-box; }}
html {{ -webkit-text-size-adjust: 100%; }}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Pretendard",
    "Noto Sans KR", "Malgun Gothic", "맑은 고딕", "Segoe UI", Roboto, sans-serif;
  line-height: 1.6;
  word-break: keep-all;
  overflow-wrap: anywhere;
}}
a {{ color: inherit; }}
.wrap {{ width: min(1120px, 100%); margin: 0 auto; padding: 0 20px; }}

.site-header {{
  background: linear-gradient(135deg, var(--hero-from), var(--hero-to));
  color: #fff5ef;
  padding: 40px 0 30px;
}}
.site-header .eyebrow {{
  margin: 0 0 8px;
  font-size: .84rem;
  letter-spacing: .04em;
  color: #ffc7ab;
  font-weight: 600;
}}
.site-header h1 {{ margin: 0 0 10px; font-size: clamp(1.55rem, 4vw, 2.2rem); line-height: 1.25; letter-spacing: -.01em; }}
.site-header .lede {{ margin: 0 0 18px; max-width: 760px; color: #f3d9cc; font-size: .98rem; }}
.stats {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px 18px; font-size: .9rem; color: #f3d9cc; }}
.stats strong {{ color: #ffffff; }}
.btn {{
  display: inline-block;
  padding: 9px 16px;
  border-radius: 999px;
  background: #ffffff;
  color: #5b220c;
  font-weight: 700;
  font-size: .88rem;
  text-decoration: none;
  transition: transform .12s ease, box-shadow .12s ease;
}}
.btn:hover {{ transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,.18); }}

.toolbar {{
  margin: 26px 0 6px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}}
#q {{
  width: 100%;
  max-width: 420px;
  padding: 11px 15px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: .94rem;
}}
#q:focus {{ outline: 2px solid var(--accent); outline-offset: 1px; border-color: transparent; }}
.chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
.chip {{
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--muted);
  padding: 7px 12px;
  border-radius: 999px;
  font: inherit;
  font-size: .82rem;
  cursor: pointer;
  transition: background .12s ease, color .12s ease, border-color .12s ease;
}}
.chip span {{ opacity: .7; margin-left: 2px; font-variant-numeric: tabular-nums; }}
.chip:hover {{ border-color: var(--accent); color: var(--accent-ink); }}
.chip.is-active {{ background: var(--accent); border-color: var(--accent); color: #ffffff; }}
.chip.is-active span {{ opacity: .9; }}

.result-count {{ margin: 14px 0 14px; font-size: .84rem; color: var(--muted); }}

.posts {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 18px;
  padding-bottom: 40px;
}}
.card {{
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: var(--shadow);
  transition: transform .14s ease, box-shadow .14s ease;
}}
.card:hover {{ transform: translateY(-2px); box-shadow: 0 2px 4px rgba(16,24,40,.06), 0 10px 24px rgba(16,24,40,.10); }}
.card[hidden] {{ display: none !important; }}
.thumb {{ display: block; aspect-ratio: 16 / 9; background: var(--accent-soft); overflow: hidden; }}
.thumb img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.card-body {{ display: flex; flex-direction: column; flex: 1; padding: 16px 18px 14px; }}
.meta {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px; font-size: .78rem; color: var(--muted); }}
.badge {{
  display: inline-block;
  max-width: 70%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent-ink);
  font-weight: 600;
  font-size: .76rem;
}}
.title {{ margin: 0 0 8px; font-size: 1.04rem; line-height: 1.42; letter-spacing: -.005em; }}
.title a {{ text-decoration: none; color: var(--ink); }}
.title a:hover {{ color: var(--accent-ink); text-decoration: underline; text-underline-offset: 3px; }}
.summary {{ margin: 0 0 10px; font-size: .9rem; color: var(--muted); line-height: 1.68; }}
.tags {{ margin: 0 0 10px; display: flex; flex-wrap: wrap; gap: 5px 8px; font-size: .76rem; color: var(--muted); }}
.tags span {{ opacity: .85; }}
.more {{ margin: auto 0 0; font-size: .82rem; }}
.more a {{ color: var(--accent-ink); font-weight: 600; text-decoration: none; }}
.more a:hover {{ text-decoration: underline; text-underline-offset: 2px; }}

.empty {{ margin: 10px 0 50px; padding: 30px 0; text-align: center; color: var(--muted); }}

.site-footer {{ border-top: 1px solid var(--line); background: var(--surface); padding: 22px 0 30px; font-size: .82rem; color: var(--muted); }}
.site-footer p {{ margin: 4px 0; }}
.site-footer a {{ color: var(--accent-ink); }}

@media (max-width: 560px) {{
  .site-header {{ padding: 28px 0 22px; }}
  .wrap {{ padding: 0 14px; }}
  .posts {{ grid-template-columns: 1fr; gap: 14px; }}
  #q {{ max-width: none; }}
}}
</style>
</head>
<body>
<header class="site-header">
  <div class="wrap">
    <p class="eyebrow">{e(BLOG_NAME)} · 티스토리 블로그 아카이브</p>
    <h1>{e(SITE_NAME)}</h1>
    <p class="lede">주식·ETF·경제부터 연말정산·지원금·세금, 부동산·청약·대출, 생활금융·보험, AI·디지털 활용법까지. 티스토리 블로그에 올린 글을 한곳에 모았습니다. 제목을 누르면 티스토리 원문으로 이동합니다.</p>
    <div class="stats">
      <span>글 <strong>{total}</strong>개</span>
      <span>최근 글 {latest_iso}</span>
      <a class="btn" href="{e(BLOG_URL)}/" target="_blank" rel="noopener">티스토리 블로그 바로가기 →</a>
    </div>
  </div>
</header>
<main class="wrap">
  <div class="toolbar">
    <input type="search" id="q" placeholder="제목·요약·태그 검색" aria-label="글 검색" autocomplete="off">
    <nav class="chips" id="chips" aria-label="카테고리 필터">
      {"".join(chips)}
    </nav>
  </div>
  <p class="result-count" id="count" aria-live="polite">전체 {total}개 글</p>
  <section class="posts" id="posts" aria-label="글 목록">
{"".join(cards)}
  </section>
  <p class="empty" id="empty" hidden>검색 결과가 없습니다.</p>
</main>
<footer class="site-footer">
  <div class="wrap">
    <p>이 페이지는 <a href="{e(RSS_URL)}">티스토리 RSS</a>와 <a href="{e(BLOG_SITEMAP_URL)}">사이트맵</a>에서 하루 두 번(09:30·21:30 KST) 자동으로 갱신됩니다. 글 전문은 <a href="{e(BLOG_URL)}/" target="_blank" rel="noopener">티스토리 블로그</a>에서 확인하세요.</p>
    <p><a href="{e(SITE_URL)}sitemap.xml">sitemap.xml</a> · <a href="robots.txt">robots.txt</a></p>
  </div>
</footer>
<script>
(function () {{
  var q = document.getElementById("q");
  var chips = document.getElementById("chips");
  var cards = Array.prototype.slice.call(document.querySelectorAll(".card"));
  var countEl = document.getElementById("count");
  var empty = document.getElementById("empty");
  var activeCat = "";
  function apply() {{
    var term = (q.value || "").trim().toLowerCase();
    var shown = 0;
    cards.forEach(function (card) {{
      var okCat = !activeCat || card.getAttribute("data-cat") === activeCat;
      var okTerm = !term || (card.getAttribute("data-search") || "").indexOf(term) !== -1;
      var show = okCat && okTerm;
      card.hidden = !show;
      if (show) shown++;
    }});
    countEl.textContent = (term || activeCat ? "검색 결과 " : "전체 ") + shown + "개 글";
    empty.hidden = shown !== 0;
  }}
  chips.addEventListener("click", function (ev) {{
    var btn = ev.target.closest ? ev.target.closest(".chip") : null;
    if (!btn) return;
    activeCat = btn.getAttribute("data-cat") || "";
    Array.prototype.forEach.call(chips.querySelectorAll(".chip"), function (b) {{
      var on = b === btn;
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    }});
    apply();
  }});
  q.addEventListener("input", apply);
}})();
</script>
</body>
</html>
"""


def build_sitemap_xml(posts: list[dict]) -> str:
    lastmod = posts[0]["date"] if posts else ""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "  <url>",
        f"    <loc>{html.escape(SITE_URL)}</loc>",
    ]
    if lastmod:
        lines.append(f"    <lastmod>{html.escape(lastmod)}</lastmod>")
    lines += [
        "    <changefreq>daily</changefreq>",
        "    <priority>1.0</priority>",
        "  </url>",
        "</urlset>",
        "",
    ]
    return "\n".join(lines)


def build_robots_txt() -> str:
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "\n"
        f"Sitemap: {SITE_URL}sitemap.xml\n"
    )


# --------------------------------------------------------------------------
# 메인
# --------------------------------------------------------------------------
def main() -> int:
    print("== 안다미로 티스토리 아카이브 갱신 시작 ==")
    posts_by_id: dict[str, dict] = load_existing()
    print(f"기존 posts.json: {len(posts_by_id)}개")

    rss_ok = False
    rss_posts: list[dict] = []
    rss_error = ""
    try:
        _channel_title, rss_posts = parse_rss(http_get(RSS_URL))
        rss_ok = True
        print(f"RSS 수집: {len(rss_posts)}개")
    except Exception as err:  # noqa: BLE001
        rss_error = str(err)
        print(f"! RSS 수집 실패: {err}")
    rss_by_id = {p["post_id"]: p for p in rss_posts}

    sitemap_ok = False
    sitemap_ids: list[str] = []
    try:
        sitemap_ids = parse_sitemap(http_get(BLOG_SITEMAP_URL))
        sitemap_ok = bool(sitemap_ids)
        print(f"티스토리 sitemap: 전체 글 {len(sitemap_ids)}개")
    except Exception as err:  # noqa: BLE001
        print(f"! sitemap 수집 실패: {err}")

    if sitemap_ok:
        all_ids = list(dict.fromkeys(sitemap_ids + list(rss_by_id.keys())))
        dropped = [pid for pid in posts_by_id if pid not in set(all_ids)]
        if dropped:
            print(f"티스토리에서 빠진 글 {len(dropped)}개는 목록에서 제외합니다: {', '.join(dropped[:10])}")
            for pid in dropped:
                posts_by_id.pop(pid, None)
    else:
        all_ids = list(dict.fromkeys(list(posts_by_id.keys()) + list(rss_by_id.keys())))
        print("! sitemap을 읽지 못해 기존 목록과 RSS만으로 갱신합니다.")

    if not all_ids:
        print("! 수집된 글이 없습니다. 파일을 쓰지 않고 종료합니다.")
        return 1

    # 최신 글 번호부터 처리
    all_ids.sort(key=lambda x: int(x) if x.isdigit() else 0, reverse=True)

    detail_fetched = 0
    detail_ok = 0
    added = 0
    refreshed = 0
    for pid in all_ids:
        existing = posts_by_id.get(pid)
        rss_post = rss_by_id.get(pid)

        if existing is None:
            added += 1
            base: dict = {}
        else:
            base = dict(existing)
        base["post_id"] = pid
        base.setdefault("url", POST_URL.format(post_id=pid))

        if rss_post:
            base = merge_into(
                base,
                rss_post,
                ("post_id", "title", "url", "published", "date", "category", "tags", "summary"),
            )
            # RSS 대표 이미지는 서명이 짧을 수 있어 상세 페이지에서 받는 값을 우선한다.
            if not base.get("thumbnail") and rss_post.get("thumbnail"):
                base["thumbnail"] = rss_post["thumbnail"]
                base["thumbnail_expires"] = rss_post.get("thumbnail_expires", "")

        needs_detail = (
            pid not in posts_by_id
            or pid in rss_by_id
            or not base.get("title")
            or not base.get("published")
            or not base.get("summary")
            or not base.get("category")
            or not base.get("thumbnail")
            or not base.get("tags")
            or expiry_soon(base.get("thumbnail_expires", ""))
        )

        if needs_detail and detail_fetched < MAX_DETAIL_FETCH:
            time.sleep(FETCH_DELAY)
            detail = fetch_detail(pid)
            detail_fetched += 1
            if detail:
                detail_ok += 1
                if pid in posts_by_id:
                    refreshed += 1
                if detail.get("thumbnail") == "":
                    # 기본 오픈그래프 이미지로 확인되면 기존 대표 이미지도 비운다.
                    base["thumbnail"] = ""
                    base["thumbnail_expires"] = ""
                base = merge_into(
                    base,
                    detail,
                    (
                        "title",
                        "url",
                        "published",
                        "date",
                        "modified",
                        "category",
                        "summary",
                        "tags",
                        "thumbnail",
                        "thumbnail_expires",
                    ),
                )

        posts_by_id[pid] = normalize_post(base)

    posts = [normalize_post(p) for p in posts_by_id.values() if p.get("title")]

    def sort_key(p: dict):
        stamp = p.get("published") or (p.get("date") + "T00:00:00+09:00" if p.get("date") else "")
        try:
            num = int(p.get("post_id") or 0)
        except ValueError:
            num = 0
        return (stamp, num)

    posts.sort(key=sort_key, reverse=True)

    if not posts:
        print("! 반영할 글이 없습니다. 파일을 쓰지 않고 종료합니다.")
        return 1

    payload = {
        "site": SITE_URL,
        "blog": {
            "id": BLOG_ID,
            "name": BLOG_NAME,
            "url": BLOG_URL,
            "rss": RSS_URL,
            "sitemap": BLOG_SITEMAP_URL,
        },
        "count": len(posts),
        "latest": posts[0].get("published", ""),
        "posts": posts,
    }
    POSTS_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    INDEX_PATH.write_text(build_index_html(posts), encoding="utf-8")
    SITEMAP_PATH.write_text(build_sitemap_xml(posts), encoding="utf-8")
    ROBOTS_PATH.write_text(build_robots_txt(), encoding="utf-8")

    print(
        f"완료: 글 {len(posts)}개 "
        f"(신규 {added}개, 상세 보완 {detail_ok}/{detail_fetched}개, 재확인 {refreshed}개)"
    )
    print(f"  - {POSTS_PATH.relative_to(ROOT)}")
    print(f"  - {INDEX_PATH.relative_to(ROOT)}")
    print(f"  - {SITEMAP_PATH.relative_to(ROOT)}")
    print(f"  - {ROBOTS_PATH.relative_to(ROOT)}")
    if not rss_ok:
        print(f"  (참고: 이번 실행에서 RSS는 실패했습니다: {rss_error})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
