
import json
import re
import html
import hashlib
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode
from difflib import SequenceMatcher


# ==========================================
# CONFIGURATION
# ==========================================

TIMEZONE = timezone(timedelta(hours=5, minutes=30))

LOOKBACK_HOURS = 30
MIN_STORIES_PER_CATEGORY = 10

OUTPUT_FILE = "news.json"

GOOGLE_NEWS_BASE = "https://news.google.com/rss/search"

HEADERS = {
    "User-Agent": "DAILY-BRIEF/1.0"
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


def is_duplicate(title, existing_titles):

    normalized = title.lower()

    for existing in existing_titles:

        similarity = SequenceMatcher(
            None,
            normalized,
            existing.lower()
        ).ratio()

        if similarity >= 0.85:
            return True

    return False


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

def collect_category(category):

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

    seen_titles = []
    seen_urls = set()

    for story in filtered:

        headline = story["headline"]

        if story["url"] in seen_urls:
            continue

        if is_duplicate(headline, seen_titles):
            continue

        seen_urls.add(story["url"])
        seen_titles.append(headline)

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
# MAIN PIPELINE
# ==========================================

def main():

    print("\n================================")
    print("          DAILY BRIEF")
    print("================================\n")

    generated_at = datetime.now(TIMEZONE)

    all_categories = []

    for category in CATEGORIES:

        result = collect_category(category)

        all_categories.append(result)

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
