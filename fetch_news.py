import json
import re
import html
import hashlib
import time
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urljoin
from difflib import SequenceMatcher

import nltk
import trafilatura
from googlenewsdecoder import gnewsdecoder

from sumy.parsers.plaintext import PlaintextParser
from sumy.nlp.tokenizers import Tokenizer
from sumy.nlp.stemmers import Stemmer
from sumy.summarizers.lex_rank import LexRankSummarizer
from sumy.utils import get_stop_words


# ==========================================
# CONFIGURATION
# ==========================================

TIMEZONE = timezone(timedelta(hours=5, minutes=30))

LOOKBACK_HOURS = 30
MIN_STORIES_PER_CATEGORY = 10

OUTPUT_FILE = "news.json"

GOOGLE_NEWS_BASE = "https://news.google.com/rss/search"

HEADERS = {
    "User-Agent": "DAILY-BRIEF/1.1"
}

SUMMARY_WORDS = 50
SUMMARY_LANGUAGE = "english"
SUMMARY_CANDIDATE_SENTENCES = 6

# Skip stories already shown in the previous day's edition
SKIP_PREVIOUS_EDITION = True

HEADLINE_STEMMER = Stemmer(SUMMARY_LANGUAGE)

HEADLINE_STOP_WORDS = set(get_stop_words(SUMMARY_LANGUAGE)) | {
    "india", "indian", "says", "said", "news", "live", "new", "amid",
    "after", "over", "year", "years", "day", "today", "watch", "key"
}


# ==========================================
# CATEGORIES AND SEARCH QUERIES
# ==========================================

CATEGORIES = [
    {
        "id": "national",
        "name": "National",
        "queries": [
            "India national news government politics parliament",
            "India Supreme Court central government policy news",
            "India elections ministries legislation national affairs"
        ]
    },
    {
        "id": "states",
        "name": "States",
        "queries": [
            "India state government news chief ministers",
            "India state politics infrastructure development",
            "India state policies regional news"
        ]
    },
    {
        "id": "international",
        "name": "International",
        "queries": [
            "world international latest news diplomacy",
            "global conflicts wars international relations",
            "United Nations world economy geopolitics"
        ]
    },
    {
        "id": "business",
        "name": "Business",
        "queries": [
            "India business economy latest news",
            "RBI banking inflation Indian markets",
            "India corporate companies trade finance"
        ]
    },
    {
        "id": "technology",
        "name": "Technology",
        "queries": [
            "India science technology latest news",
            "artificial intelligence technology research",
            "ISRO space technology scientific discoveries"
        ]
    },
    {
        "id": "sports",
        "name": "Sports",
        "queries": [
            "India sports latest news cricket",
            "international football tennis badminton sports",
            "Indian athletes tournaments championships"
        ]
    },
    {
        "id": "environment",
        "name": "Environment",
        "queries": [
            "India environment climate change news",
            "India pollution wildlife conservation news",
            "global climate biodiversity sustainability"
        ]
    },
    {
        "id": "society",
        "name": "Society",
        "queries": [
            "India education healthcare social news",
            "India society culture important developments",
            "India public health education social issues"
        ]
    }
]


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def clean_text(text):

    if not text:
        return ""

    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def parse_date(date_string):

    if not date_string:
        return None

    try:
        date = parsedate_to_datetime(date_string)

        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)

        return date.astimezone(timezone.utc)

    except (TypeError, ValueError, OverflowError):
        return None


def make_story_id(title, url):

    value = f"{title.lower()}|{url}"

    return hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()[:12]


def headline_keywords(title):

    words = re.findall(r"[a-z0-9]+", title.lower())

    return {
        HEADLINE_STEMMER(word)
        for word in words
        if len(word) > 2
        and word not in HEADLINE_STOP_WORDS
        and not re.fullmatch(r"20\d\d", word)
    }


def is_same_story(title, existing):

    # Near-identical wording
    if SequenceMatcher(None, title.lower(), existing.lower()).ratio() >= 0.85:
        return True

    # Same event, different wording: compare important words
    a = headline_keywords(title)
    b = headline_keywords(existing)

    shared = len(a & b)
    smaller = max(1, min(len(a), len(b)))

    return (
        (shared >= 3 and shared / smaller >= 0.5)
        or (shared >= 2 and shared / smaller >= 0.75)
    )


def is_duplicate(title, existing_titles):

    return any(
        is_same_story(title, existing)
        for existing in existing_titles
    )


def load_previous_edition_headlines(today):

    try:
        with open(OUTPUT_FILE, encoding="utf-8") as file:
            data = json.load(file)

    except (FileNotFoundError, json.JSONDecodeError):
        return []

    # Same-day re-runs refresh the edition instead of skipping its stories
    if data.get("edition_date") == today:
        return []

    return [
        story["headline"]
        for category in data.get("categories", [])
        for story in category.get("stories", [])
    ]


def extract_publisher(title, source):

    parts = title.rsplit(" - ", 1)

    if len(parts) == 2:

        title = parts[0].strip()

        if not source:
            source = parts[1].strip()

    return title, source


# ==========================================
# BUILD RSS URL
# ==========================================

def build_feed_url(query):

    params = {
        "q": f"{query} when:2d",
        "hl": "en-IN",
        "gl": "IN",
        "ceid": "IN:en"
    }

    return GOOGLE_NEWS_BASE + "?" + urlencode(params)


# ==========================================
# FETCH RSS
# ==========================================

def fetch_rss(query):

    url = build_feed_url(query)

    request = urllib.request.Request(
        url,
        headers=HEADERS
    )

    try:

        with urllib.request.urlopen(
            request,
            timeout=25
        ) as response:

            xml_data = response.read()

        root = ET.fromstring(xml_data)

        items = root.findall(".//item")

        atom_namespace = "{http://www.w3.org/2005/Atom}"

        if not items:

            items = root.findall(
                f".//{atom_namespace}entry"
            )

        stories = []

        for item in items:

            # Headline
            title = item.findtext("title")

            if not title:
                title = item.findtext(
                    f"{atom_namespace}title"
                )

            title = clean_text(title)

            if not title:
                continue

            # Article URL
            link = item.findtext("link")

            if not link:

                atom_link = item.find(
                    f"{atom_namespace}link"
                )

                if atom_link is not None:
                    link = atom_link.attrib.get("href")

            if not link:
                continue

            # Publication date
            published = item.findtext("pubDate")

            if not published:
                published = item.findtext(
                    f"{atom_namespace}published"
                )

            if not published:
                published = item.findtext(
                    f"{atom_namespace}updated"
                )

            published_date = parse_date(published)

            if not published_date:
                continue

            # Publisher
            source_element = item.find("source")

            source = ""

            if source_element is not None:
                source = clean_text(source_element.text)

            # Remove publisher suffix from headline
            title, source = extract_publisher(
                title,
                source
            )

            stories.append({
                "headline": title,
                "source": source or "Unknown source",
                "published_at": published_date,
                "url": link
            })

        return stories

    except Exception as error:

        print(f"RSS error: {query} | {error}")

        return []


# ==========================================
# COLLECT CATEGORY STORIES
# ==========================================

def collect_category(category, global_seen_urls, global_seen_titles):

    print(f"\nFetching: {category['name']}")

    raw_stories = []

    # Run multiple searches for better coverage
    for query in category["queries"]:

        print(f"  Searching: {query}")

        results = fetch_rss(query)

        print(f"  Found: {len(results)}")

        raw_stories.extend(results)

    now = datetime.now(timezone.utc)

    cutoff = now - timedelta(
        hours=LOOKBACK_HOURS
    )

    # Keep recent stories
    filtered = [
        story for story in raw_stories
        if cutoff <= story["published_at"] <= now
    ]

    # Latest first
    filtered.sort(
        key=lambda story: story["published_at"],
        reverse=True
    )

    selected = []

    for story in filtered:

        headline = story["headline"]

        # Skip duplicates within this category and across categories
        if story["url"] in global_seen_urls:
            continue

        if is_duplicate(headline, global_seen_titles):
            continue

        global_seen_urls.add(story["url"])
        global_seen_titles.append(headline)

        published_ist = story["published_at"].astimezone(
            TIMEZONE
        )

        selected.append({
            "id": make_story_id(
                headline,
                story["url"]
            ),
            "headline": headline,
            "source": story["source"],
            "published_at": published_ist.isoformat(),
            "url": story["url"]
        })

        if len(selected) >= MIN_STORIES_PER_CATEGORY:
            break

    print(
        f"Final stories: {len(selected)} / "
        f"{MIN_STORIES_PER_CATEGORY}"
    )

    if len(selected) < MIN_STORIES_PER_CATEGORY:

        print(
            f"WARNING: Not enough unique recent stories "
            f"for {category['name']}"
        )

    return {
        "id": category["id"],
        "name": category["name"],
        "stories": selected
    }


# ==========================================
# ARTICLE SUMMARIES (sumy, no AI)
# ==========================================

class SimpleTokenizer:

    """Regex fallback used when NLTK's punkt data can't be downloaded."""

    language = SUMMARY_LANGUAGE

    def to_sentences(self, paragraph):

        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“‘])", paragraph)

        return tuple(part.strip() for part in parts if part.strip())

    def to_words(self, sentence):

        return tuple(re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?", sentence))


def setup_summarizer():

    nltk.download("punkt", quiet=True)
    nltk.download("punkt_tab", quiet=True)

    try:
        tokenizer = Tokenizer(SUMMARY_LANGUAGE)
        tokenizer.to_sentences("Test one. Test two.")
        print("Sentence splitter: NLTK punkt")

    except LookupError:
        tokenizer = SimpleTokenizer()
        print("Sentence splitter: simple fallback (NLTK data unavailable)")

    summarizer = LexRankSummarizer(Stemmer(SUMMARY_LANGUAGE))
    summarizer.stop_words = get_stop_words(SUMMARY_LANGUAGE)

    return summarizer, tokenizer


def load_previous_summaries():

    try:
        with open(OUTPUT_FILE, encoding="utf-8") as file:
            data = json.load(file)

        return {
            story["id"]: story
            for category in data.get("categories", [])
            for story in category.get("stories", [])
            if story.get("summary")
        }

    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def resolve_article_url(url, attempts=3):

    if "news.google.com" not in url:
        return url

    for attempt in range(1, attempts + 1):

        try:
            result = gnewsdecoder(url, interval=attempt)

            if result.get("success") or result.get("status"):
                return result.get("decoded_url") or url

            reason = result.get("message", "unknown reason")

        except Exception as error:
            reason = error

        if attempt < attempts:
            time.sleep(attempt * 3)

    print(f"    Decode failed: {reason}")

    return url


def clean_image_url(image, page_url):

    if not image:
        return ""

    image = urljoin(page_url, image.strip())

    # The site is served over https, so http images would be blocked
    if image.startswith("http://"):
        image = "https://" + image[len("http://"):]

    if not image.startswith("https://"):
        return ""

    # Skip site logos and placeholder graphics
    if re.search(r"logo|placeholder|default[-_]?(image|thumb|og)|favicon", image, re.I):
        return ""

    return image


def fetch_article(url):

    try:
        downloaded = trafilatura.fetch_url(url)

        if not downloaded:
            return "", ""

        text = trafilatura.extract(downloaded) or ""

        metadata = trafilatura.extract_metadata(downloaded)

        image = clean_image_url(
            metadata.image if metadata else "",
            url
        )

        return text, image

    except Exception as error:
        print(f"    Extract error: {error}")

    return "", ""


def trim_words(text, count=SUMMARY_WORDS):

    words = text.split()

    if len(words) <= count:
        return text

    return " ".join(words[:count]).rstrip(",;:") + "…"


def summarize(summarizer, tokenizer, text):

    if not text:
        return ""

    if len(text.split()) < 40:
        return trim_words(text)

    try:
        parser = PlaintextParser.from_string(
            text,
            tokenizer
        )

        sentences = [
            str(sentence)
            for sentence in summarizer(
                parser.document,
                SUMMARY_CANDIDATE_SENTENCES
            )
        ]

    except Exception as error:
        print(f"    Summary error: {error}")
        return trim_words(text)

    # sumy returns sentences in article order; keep adding until ~50 words
    chosen = []
    word_total = 0

    for sentence in sentences:

        length = len(sentence.split())

        if chosen and word_total + length > SUMMARY_WORDS + 10:
            break

        chosen.append(sentence)
        word_total += length

        if word_total >= SUMMARY_WORDS:
            break

    return trim_words(" ".join(chosen))


def add_summaries(categories):

    print("\nSummarizing articles...")

    summarizer, tokenizer = setup_summarizer()

    previous = load_previous_summaries()

    done = 0

    for category in categories:

        for story in category["stories"]:

            cached = previous.get(story["id"])

            # Older editions have no "image" field, so re-fetch those once
            if cached and "image" in cached:
                story["summary"] = cached["summary"]
                story["url"] = cached.get("url", story["url"])
                story["image"] = cached["image"]
                done += 1
                continue

            print(f"  {story['headline'][:70]}")

            story["url"] = resolve_article_url(story["url"])

            text, image = fetch_article(story["url"])

            story["summary"] = summarize(summarizer, tokenizer, text)

            story["image"] = image

            if story["summary"]:
                done += 1

    print(f"Summaries ready: {done}")


# ==========================================
# MAIN PIPELINE
# ==========================================

def main():

    print("\n================================")
    print("          DAILY BRIEF")
    print("================================\n")

    generated_at = datetime.now(TIMEZONE)

    all_categories = []

    global_seen_urls = set()
    global_seen_titles = []

    if SKIP_PREVIOUS_EDITION:

        previous_headlines = load_previous_edition_headlines(
            generated_at.strftime("%Y-%m-%d")
        )

        global_seen_titles.extend(previous_headlines)

        print(f"Skipping stories from previous edition: {len(previous_headlines)}")

    for category in CATEGORIES:

        result = collect_category(
            category,
            global_seen_urls,
            global_seen_titles
        )

        all_categories.append(result)

    add_summaries(all_categories)

    total_stories = sum(
        len(category["stories"])
        for category in all_categories
    )

    target_stories = (
        len(CATEGORIES) * MIN_STORIES_PER_CATEGORY
    )

    output = {
        "edition_date": generated_at.strftime("%Y-%m-%d"),
        "generated_at": generated_at.isoformat(),
        "timezone": "Asia/Kolkata",
        "total_stories": total_stories,
        "target_stories": target_stories,
        "categories": all_categories
    }

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n================================")
    print(f"Total stories: {total_stories}")
    print(f"Target stories: {target_stories}")

    if total_stories < target_stories:
        print("WARNING: Daily target not reached.")

    print(f"Output file: {OUTPUT_FILE}")
    print("================================\n")


if __name__ == "__main__":
    main()
