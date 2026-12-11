import datetime, html, re, sys, time, unicodedata, urllib.parse
from operator import ge, gt, lt
from urllib.parse import urlparse
import feedparser, requests
from zoneinfo import ZoneInfo

LT = chr(60)   # 여는 꺾쇠
GT = chr(62)   # 닫는 꺾쇠

KST = ZoneInfo("Asia/Seoul")
now = datetime.datetime.now(KST)
today = now.strftime("%Y-%m-%d")
updated = now.strftime("%Y-%m-%d %H:%M")

NORMAL = ["네이버 검색", "검색 엔진", "구글 검색", "SEO 최적화", "다음 포털", "티스토리", "빙 검색", "애드포스트", "구글 블로그 스팟", "애드센스", "데이블", "카카오", "애드핏", "AIO", "AEO", "GEO", "구글 블로그", "워드프레스"]   # 일반 검색 (기사 어디든 포함)
STRICT = ["네이버 블로그", "블로그", "검색"]                    # 제목 맨 앞에 있는 기사만
MAX_PER_QUERY = 5
MAX_TITLE = 200               # 제목 최대 글자 수
MAX_BYTES = 3 * 1024 * 1024   # 응답 최대 크기
MAX_SECONDS = 40              # 응답 최대 수신 시간
LINK_HOST = "news.google.com"  # 이 호스트의 https 링크만 허용

# 제목에 들어 있으면 제외할 단어 (필요하면 추가/삭제하세요)
BLOCK_WORDS = ["성매매", "야동", "몰카", "불법촬영", "음란"]

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def host_ok(url):
    # https 이고 호스트가 LINK_HOST 인 주소만 True
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    return u.scheme == "https" and host == LINK_HOST


def feed_url(q):
    return ("https://news.google.com/rss/search?q="
            + urllib.parse.quote(q + " when:1d")
            + "&hl=ko&gl=KR&ceid=KR:ko")


def fetch_entries(url, retries=4):
    for i in range(retries):
        status = None
        try:
            t0 = time.monotonic()
            with requests.get(url, headers=HEADERS, timeout=(10, 20), stream=True) as r:
                if not host_ok(r.url):
                    print("예상 밖 주소로 이동하여 중단: " + str(r.url), file=sys.stderr)
                    return []
                buf, ok = bytearray(), True
                for chunk in r.iter_content(65536):
                    buf.extend(chunk)
                    if gt(len(buf), MAX_BYTES) or gt(time.monotonic() - t0, MAX_SECONDS):
                        ok = False
                        break
                status = r.status_code
            if ok and status == 200:
                entries = feedparser.parse(bytes(buf)).entries
                if entries:
                    return entries
            print(f"retry {i + 1}: status={status}", file=sys.stderr)
        except requests.RequestException as ex:
            print(f"retry {i + 1}: {ex}", file=sys.stderr)
        time.sleep(3 * (i + 1))   # 3, 6, 9초 대기
    return []


# 제목 앞의 [단독], (종합) 같은 말머리 제거용 (꺾쇠 문자를 직접 쓰지 않고 조립)
TAG = re.compile(r"^(\s*[\[\(" + LT + r"「『][^\]\)" + GT + r"」』]*[\]\)" + GT + r"」』])+\s*")


def safe_title(raw):
    t = re.sub(r"[\x00-\x1f\x7f]", " ", str(raw))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:MAX_TITLE]


def blocked(title):
    t = unicodedata.normalize("NFKC", title).lower()
    return any(unicodedata.normalize("NFKC", w).lower() in t for w in BLOCK_WORDS)


# ---------- HTML 조립 도구 (꺾쇠 문자를 직접 쓰지 않음) ----------
def attr_str(attrs):
    out = ""
    for k, v in attrs.items():
        name = k.rstrip("_").replace("_", "-")
        out += " " + name + '="' + html.escape(str(v), quote=True) + '"'
    return out


def el(name, inner="", **attrs):
    return LT + name + attr_str(attrs) + GT + inner + LT + "/" + name + GT


def meta(**attrs):
    return LT + "meta" + attr_str(attrs) + GT


# ---------- 수집 ----------
jobs = [(k, False) for k in NORMAL] + [(k, True) for k in STRICT]

seen, sections = set(), []
for kw, strict in jobs:
    q = f'intitle:"{kw}"' if strict else f'"{kw}"'
    items = []
    for e in fetch_entries(feed_url(q)):
        raw_title = e.get("title", "")
        link = str(e.get("link", ""))
        title = safe_title(raw_title)
        if lt(len(title), 2) or blocked(title):
            continue
        if not host_ok(link):
            continue
        if strict:
            head_title = TAG.sub("", title)
            if not head_title.lower().startswith(kw.lower()):
                continue
        if link in seen:
            continue
        seen.add(link)
        items.append(el("li", el("a", html.escape(title), href=link,
                                 target="_blank", rel="noopener noreferrer")))
        if ge(len(items), MAX_PER_QUERY):
            break
    if items:
        sections.append(el("h2", html.escape(kw)) + el("ul", "".join(items)))
    time.sleep(1.5)   # 쿼리 사이 대기 (차단 방지)

if not sections:
    print("뉴스가 0건이라 발행을 중단합니다.", file=sys.stderr)
    sys.exit(1)   # 워크플로가 실패로 표시되고, 기존 index.html이 덮어써지지 않음

# ---------- 스타일 (CSP 해시로 허용) ----------
CSS = ("body{max-width:720px;margin:auto;padding:16px;font-family:sans-serif}\n"
       ".foot{color:#888;font-size:.85em;margin-top:2em}\n")

import base64, hashlib
css_hash = base64.b64encode(hashlib.sha256(CSS.encode("utf-8")).digest()).decode()
CSP = ("default-src 'none'; style-src 'sha256-" + css_hash + "'; "
       "base-uri 'none'; form-action 'none'")

head = (
    meta(charset="utf-8")
    + meta(**{"http-equiv": "Content-Security-Policy", "content": CSP})
    + meta(name="referrer", content="no-referrer")
    + meta(name="viewport", content="width=device-width, initial-scale=1")
    + meta(property="og:title", content="오늘의 블로그 뉴스 (" + today + ")")
    + meta(property="og:description", content="블로그·애드센스·SEO 관련 최신 뉴스 모음")
    + el("title", "오늘의 블로그 뉴스")
    + el("style", CSS)
)
body = (
    el("h1", "📰 오늘의 블로그 뉴스 (" + today + ")")
    + "".join(sections)
    + el("p", "마지막 갱신 " + updated, class_="foot")
)
page = LT + "!doctype html" + GT + "\n" + el("html", el("head", head) + el("body", body), lang="ko")
open("index.html", "w", encoding="utf-8").write(page)
print(f"완료: 섹션 {len(sections)}개, 링크 {len(seen)}개 발행", file=sys.stderr)
