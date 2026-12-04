import base64
import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from urllib.parse import urlencode, urljoin

import trafilatura

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from fetch_news import (
    GOOGLE_NEWS_BASE,
    TIMEZONE,
    clean_text,
    parse_date,
    resolve_article_url
)


# ==========================================
# CONFIGURATION
# ==========================================

OUTPUT_FILE = "editorials.json"

EDITORIALS_PER_LANGUAGE = 10

# (lookback hours, max per paper). Editorials come out once a day, so the
# window and the per-paper cap are widened only if a language is still short.
SELECTION_PASSES = [(36, 3), (72, 3), (72, 5)]

MIN_WORDS = {"en": 250, "hi": 200}
WORDS_PER_MINUTE = {"en": 220, "hi": 180}

# Some sites block non-browser user agents.
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"
}

# Must match the browser side (script.js reads these from editorials.json).
KDF_SALT = "daily-brief/editorials/v1"
KDF_ITERATIONS = 600_000
HKDF_INFO = "daily-brief editorials v1"

# Public half of the key derived from the password (tools/make_editorial_key.py).
# It can only lock editorials; unlocking needs the password.
EDITORIAL_PUBLIC_KEY = "TA+qARAfs0sK+yFM2hLLhvmFT3KgBNOH+q3nsGSp8Eo="

# Free-to-read sources only, in priority order. Each source can have an RSS
# "feed", an editorial listing "page" and/or a Google News "google" query.
# "match" keeps only editorial/opinion URLs.
SOURCES = [

    # ENGLISH
    {
        "name": "The Indian Express",
        "language": "en",
        "feed": "https://indianexpress.com/section/opinion/editorials/feed/",
        "match": "/opinion/editorials/"
    },
    {
        "name": "Hindustan Times",
        "language": "en",
        "feed": "https://www.hindustantimes.com/feeds/rss/editorials/rssfeed.xml",
        "match": "/editorials/"
    },
    {
        "name": "The Times of India",
        "language": "en",
        "page": "https://timesofindia.indiatimes.com/blogs/toi-editorials/",
        "match": "/blogs/toi-editorials/"
    },
    {
        "name": "Deccan Herald",
        "language": "en",
        "google": "site:deccanherald.com/opinion/editorial",
        "match": "/opinion/editorial/"
    },
    {
        "name": "The Statesman",
        "language": "en",
        "page": "https://www.thestatesman.com/opinion",
        "match": "/opinion/",
        # Pages open with a stray caption/teaser from another story.
        "drop_leading": 1
    },
    {
        "name": "The Pioneer",
        "language": "en",
        "google": "site:dailypioneer.com/opinion",
        "match": "/opinion/"
    },

    # HINDI
    {
        "name": "दैनिक जागरण",
        "language": "hi",
        "page": "https://www.jagran.com/editorial-hindi.html",
        "google": "site:jagran.com/editorial",
        "match": "/editorial/"
    },
    {
        "name": "जनसत्ता",
        "language": "hi",
        "google": "site:jansatta.com/editorial",
        "match": "/editorial/"
    },
    {
        "name": "हिन्दुस्तान",
        "language": "hi",
        "page": "https://www.livehindustan.com/blog/editorial",
        "match": "/blog/"
    },
    {
        "name": "अमर उजाला",
        "language": "hi",
        "feed": "https://www.amarujala.com/rss/columns.xml",
        "match": "/columns/opinion/"
    },
    {
        "name": "नवभारत टाइम्स",
        "language": "hi",
        "google": "site:navbharattimes.indiatimes.com/opinion",
        "match": "/opinion/"
    },
    {
        "name": "दैनिक भास्कर",
        "language": "hi",
        "page": "https://www.bhaskar.com/opinion",
        "match": "/opinion/"
    }
]

# Lines that are site furniture, not part of the editorial.
JUNK_LINE = re.compile(
    r"^(also read|read more|read also|subscribe|click here|follow us|download|"
    r"first published|published on|updated on|views expressed|this piece appeared|"
    r"disclaimer|advertisement|sign up|catch all the|share this|author:|"
    r"यह भी पढ़ें|ये भी पढ़ें|इसे भी पढ़ें|डिस्क्लेमर|अस्वीकरण|सब्सक्राइब|"
    r"फॉलो करें|क्लिक करें|विज्ञापन)",
    re.I
)

# Short in-article promos ("Experience a more refined e-paper today").
PROMO_LINE = re.compile(
    r"e-?paper|newsletter|whatsapp|telegram|app store|google play|ई-पेपर|ऐप डाउनलोड",
    re.I
)

TITLE_PREFIX = re.compile(
    r"^(जागरण संपादकीय|संपादकीय|विचार|नजरिया|editorial|opinion)\s*[:|–-]?\s+",
    re.I
)

# Article URLs end in a multi-word slug; section and tag pages don't.
ARTICLE_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+){3,}", re.I)


# ==========================================
# FETCHING
# ==========================================

def http_get(url, attempts=2):

    request = urllib.request.Request(url, headers=BROWSER_HEADERS)

    for attempt in range(1, attempts + 1):

        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                return response.read()

        except urllib.error.HTTPError as error:

            if error.code != 429 or attempt == attempts:
                raise

            time.sleep(15)


def is_article_url(url, source):

    last_part = url.split("?")[0].rstrip("/").split("/")[-1]

    return source["match"] in url and bool(ARTICLE_SLUG.search(last_part))


def parse_feed(xml_data):

    # Some publisher feeds contain bare "&" characters.
    xml_data = re.sub(
        rb"&(?!amp;|lt;|gt;|quot;|apos;|#)",
        b"&amp;",
        xml_data
    )

    root = ET.fromstring(xml_data)

    items = []

    for item in root.findall(".//item"):

        items.append({
            "title": clean_text(item.findtext("title")),
            "url": (item.findtext("link") or "").strip(),
            "published": parse_date(item.findtext("pubDate"))
        })

    return items


def google_feed_url(source):

    language = source["language"]

    params = {
        "q": f"{source['google']} when:3d",
        "hl": "hi" if language == "hi" else "en-IN",
        "gl": "IN",
        "ceid": "IN:hi" if language == "hi" else "IN:en"
    }

    return GOOGLE_NEWS_BASE + "?" + urlencode(params)


def strip_publisher(title):

    # Google News titles end with " - Publisher".
    return re.sub(r"\s+[-|]\s+[^-|]{2,40}$", "", title).strip()


def listing_page_items(page_url, source):

    page = http_get(page_url).decode("utf-8", "ignore")

    items = []

    seen = set()

    # Listing pages are newest first, so keep the page order.
    for href in re.findall(r'href="([^"#]+)"', page):

        url = urljoin(page_url, html.unescape(href))

        if url in seen or not is_article_url(url, source):
            continue

        seen.add(url)

        items.append({"title": "", "url": url, "published": None})

    return items


def fetch_candidates(source):

    items = []

    if source.get("feed"):
        try:
            feed_items = parse_feed(http_get(source["feed"]))
            items += [item for item in feed_items if is_article_url(item["url"], source)]
        except Exception as error:
            print(f"  {source['name']}: feed failed ({error})")

    if source.get("page"):
        try:
            items += listing_page_items(source["page"], source)
        except Exception as error:
            print(f"  {source['name']}: page failed ({error})")

    # Google links are checked against "match" after decoding.
    if source.get("google"):
        try:
            google_items = parse_feed(http_get(google_feed_url(source)))

            for item in google_items:
                item["title"] = strip_publisher(item["title"])

            items += google_items

            time.sleep(3)

        except Exception as error:
            print(f"  {source['name']}: Google News failed ({error})")

    unique = []

    seen = set()

    for item in items:

        if item["url"] in seen:
            continue

        seen.add(item["url"])

        item["source"] = source

        unique.append(item)

    # Dated items first (newest first), then undated ones in page order.
    unique.sort(
        key=lambda item: item["published"] or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True
    )

    print(f"  {source['name']}: {len(unique)} candidates")

    return unique


# ==========================================
# ARTICLE TEXT
# ==========================================

def is_paywalled(page):

    return bool(re.search(r'"isAccessibleForFree"\s*:\s*"?false', page, re.I))


def devanagari_ratio(text):

    letters = [char for char in text if char.isalpha()]

    if not letters:
        return 0

    hindi = sum(1 for char in letters if "\u0900" <= char <= "\u097f")

    return hindi / len(letters)


def clean_paragraphs(text):

    paragraphs = []

    seen = set()

    for line in text.splitlines():

        line = re.sub(r"\s+", " ", line).strip()

        line = re.sub(r"^[-•*]\s+", "• ", line)

        words = len(line.split())

        if words < 4 or JUNK_LINE.match(line):
            continue

        if words <= 12 and PROMO_LINE.search(line):
            continue

        if line in seen:
            continue

        seen.add(line)
        paragraphs.append(line)

    # Trailing bullet lines are "more from this author" link lists.
    while paragraphs and paragraphs[-1].startswith("• "):
        paragraphs.pop()

    return paragraphs


def drop_repeated_title(paragraphs, title):

    # Many pages repeat the headline as the first line of the body.
    while paragraphs:

        first = re.sub(r"\W+", " ", paragraphs[0]).strip().lower()
        heading = re.sub(r"\W+", " ", title).strip().lower()

        if not first or len(first.split()) > len(heading.split()) + 6:
            break

        if heading in first or SequenceMatcher(None, first, heading).ratio() >= 0.7:
            paragraphs.pop(0)
        else:
            break

    return paragraphs


def clean_title(title, language):

    title = re.sub(r"\s+[|]\s+.*$", "", title or "").strip()

    # Some Hindi pages append an English version: "हिंदी शीर्षक - English title".
    if language == "hi":
        title = re.sub(r"\s+-\s+[^\u0900-\u097f]+$", "", title)

    return TITLE_PREFIX.sub("", title).strip()


def parse_iso_date(value):

    try:
        date = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None

    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


def fetch_editorial(item):

    source = item["source"]

    url = resolve_article_url(item["url"])

    if not is_article_url(url, source):
        return None

    try:
        page = http_get(url).decode("utf-8", "ignore")

    except Exception:
        page = trafilatura.fetch_url(url) or ""

    if not page:
        return None

    label = (item["title"] or url)[:60]

    if is_paywalled(page):
        print(f"    Skipped (paywall): {label}")
        return None

    text = trafilatura.extract(
        page,
        favor_precision=True,
        include_comments=False,
        include_tables=False,
        deduplicate=True
    ) or ""

    language = source["language"]

    metadata = trafilatura.extract_metadata(page)

    title = item["title"] or strip_publisher((metadata.title if metadata else "") or "")

    title = clean_title(title, language)

    if not title:
        return None

    paragraphs = clean_paragraphs(text)[source.get("drop_leading", 0):]

    paragraphs = drop_repeated_title(paragraphs, title)

    words = sum(len(paragraph.split()) for paragraph in paragraphs)

    if words < MIN_WORDS[language]:
        print(f"    Skipped ({words} words): {label}")
        return None

    if language == "hi" and devanagari_ratio(" ".join(paragraphs)) < 0.6:
        return None

    published = item["published"] or parse_iso_date(metadata.date if metadata else None)

    return {
        "id": hashlib.sha256(url.encode("utf-8")).hexdigest()[:12],
        "language": language,
        "source": source["name"],
        "title": title,
        "published_at": published.isoformat() if published else "",
        "words": words,
        "read_minutes": max(1, round(words / WORDS_PER_MINUTE[language])),
        "paragraphs": paragraphs
    }


# ==========================================
# SELECTION
# ==========================================

def is_recent(date, hours):

    # Undated items are checked again once the article page gives a date.
    if not date:
        return True

    return date >= datetime.now(timezone.utc) - timedelta(hours=hours)


def load_editorial(item):

    if "editorial" not in item:
        item["editorial"] = fetch_editorial(item)
        time.sleep(1)

    return item["editorial"]


def same_title(a, b):

    return SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.8


def pick_editorials(language, candidates_by_source):

    picked = []

    def is_repeat(title):
        return any(same_title(title, e["title"]) for e in picked)

    for hours, per_source in SELECTION_PASSES:

        if len(picked) >= EDITORIALS_PER_LANGUAGE:
            break

        queues = {
            name: [
                item for item in items
                if not item.get("picked") and is_recent(item["published"], hours)
            ]
            for name, items in candidates_by_source.items()
        }

        # Round-robin so the top papers lead but no single paper dominates.
        while len(picked) < EDITORIALS_PER_LANGUAGE and any(queues.values()):

            for name, queue in queues.items():

                if len(picked) >= EDITORIALS_PER_LANGUAGE:
                    break

                if not queue:
                    continue

                if sum(1 for e in picked if e["source"] == name) >= per_source:
                    queue.clear()
                    continue

                item = queue.pop(0)

                if item["title"] and is_repeat(item["title"]):
                    continue

                editorial = load_editorial(item)

                if not editorial or is_repeat(editorial["title"]):
                    continue

                if not is_recent(parse_iso_date(editorial["published_at"]), hours):
                    continue

                item["picked"] = True

                picked.append(editorial)

                print(f"    + {editorial['words']:4} words | {editorial['source']} | {editorial['title'][:55]}")

    print(f"  {language.upper()}: {len(picked)} editorials")

    return picked


# ==========================================
# ENCRYPTION
# ==========================================

def b64(data):

    return base64.b64encode(data).decode()


def encrypt(payload):

    recipient = X25519PublicKey.from_public_bytes(
        base64.b64decode(EDITORIAL_PUBLIC_KEY)
    )

    ephemeral = X25519PrivateKey.generate()

    shared = ephemeral.exchange(recipient)

    key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=KDF_SALT.encode("utf-8"),
        info=HKDF_INFO.encode("utf-8")
    ).derive(shared)

    iv = os.urandom(12)

    ciphertext = AESGCM(key).encrypt(
        iv,
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        None
    )

    ephemeral_public = ephemeral.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw
    )

    return {
        "kdf_salt": KDF_SALT,
        "kdf_iterations": KDF_ITERATIONS,
        "hkdf_info": HKDF_INFO,
        "ephemeral_public_key": b64(ephemeral_public),
        "iv": b64(iv),
        "ciphertext": b64(ciphertext)
    }


# ==========================================
# MAIN PIPELINE
# ==========================================

def main():

    print("\n================================")
    print("     DAILY BRIEF EDITORIALS")
    print("================================\n")

    generated_at = datetime.now(TIMEZONE)

    editorials = []

    for language in ("en", "hi"):

        print(f"\n{language.upper()} sources")

        candidates_by_source = {}

        for source in SOURCES:

            if source["language"] != language:
                continue

            candidates_by_source[source["name"]] = fetch_candidates(source)

        editorials.extend(pick_editorials(language, candidates_by_source))

    if not editorials:
        print("No editorials found; keeping the previous file.")
        return

    # Titles and sources stay readable; full texts are locked.
    output = {
        "generated_at": generated_at.isoformat(),
        "items": [
            {key: value for key, value in editorial.items() if key != "paragraphs"}
            for editorial in editorials
        ],
        "locked": encrypt({
            editorial["id"]: editorial["paragraphs"]
            for editorial in editorials
        })
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)

    print("\n================================")
    print(f"Editorials: {len(editorials)}")
    print(f"Output file: {OUTPUT_FILE}")
    print("================================\n")


if __name__ == "__main__":
    main()
