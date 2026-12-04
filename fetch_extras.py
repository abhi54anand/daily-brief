import hashlib
import html
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone

import trafilatura

from fetch_news import (
    TIMEZONE,
    clean_image_url,
    clean_text,
    parse_date,
    setup_summarizer,
    summarize
)


# ==========================================
# CONFIGURATION
# ==========================================

OUTPUT_FILE = "extras.json"

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9"
}

# Wikimedia blocks generic user agents; it asks for a descriptive one.
WIKI_HEADERS = {
    "User-Agent": "DailyBrief/1.1 (https://github.com/abhi54anand/daily-brief; personal news site)"
}

PIB_RELEASES_PAGE = "https://pib.gov.in/allRel.aspx?reg=3&lang=1"
PIB_RELEASE_URL = "https://pib.gov.in/PressReleasePage.aspx?PRID={}"
PIB_MAX_RELEASES = 40

WIKI_FEATURED = "https://en.wikipedia.org/api/rest_v1/feed/featured/{:%Y/%m/%d}"
WIKI_ON_THIS_DAY = "https://en.wikipedia.org/api/rest_v1/feed/onthisday/all/{:%m/%d}"
ON_THIS_DAY_EVENTS = 12
ON_THIS_DAY_PEOPLE = 6

WORD_FEEDS = [
    ("Merriam-Webster", "https://www.merriam-webster.com/wotd/feed/rss2"),
    ("Wordsmith.org", "https://wordsmith.org/awad/rss1.xml")
]

REVIEWS_FEED = "https://www.bollywoodhungama.com/rss/movie-review.xml"
REVIEWS_SOURCE = "Bollywood Hungama"
REVIEWS_PER_LANGUAGE = 8
REVIEWS_MAX_DAYS = 60

# Bollywood Hungama tags non-Hindi films in the URL ("hexed-english").
OTHER_FILM_LANGUAGES = ("tamil", "telugu", "malayalam", "kannada", "marathi", "bengali", "punjabi", "gujarati")

INDIA_WORDS = re.compile(r"\bIndia|Indian\b|Mumbai|Delhi|Kolkata|Chennai|Bengal|Bombay", re.I)


# ==========================================
# HELPERS
# ==========================================

def http_get(url, headers=BROWSER_HEADERS):

    request = urllib.request.Request(url, headers=headers)

    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read()


def get_json(url):

    return json.loads(http_get(url, WIKI_HEADERS))


def parse_feed(xml_data):

    xml_data = re.sub(rb"&(?!amp;|lt;|gt;|quot;|apos;|#)", b"&amp;", xml_data)

    return ET.fromstring(xml_data).findall(".//item")


SMALL_WORDS = {"a", "an", "and", "as", "at", "between", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}


def strip_tags(text):

    text = clean_text(re.sub(r"<[^>]+>", " ", text or ""))

    # Removing tags leaves gaps like "dies at 93 ." or "word , meaning".
    text = re.sub(r"\s+([.,;:!?)])", r"\1", text)

    return re.sub(r"\(\s+", "(", text)


def title_case(text):

    words = text.title().split()

    return " ".join(
        word.lower() if index and word.lower() in SMALL_WORDS else word
        for index, word in enumerate(words)
    )


def make_id(value):

    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def load_previous():

    try:
        with open(OUTPUT_FILE, encoding="utf-8") as file:
            return json.load(file)

    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def india_first(items):

    # Stable sort: India-related entries first, original order otherwise.
    return sorted(items, key=lambda item: not INDIA_WORDS.search(item["text"]))


# ==========================================
# PIB PRESS RELEASES
# ==========================================

def pib_release_list():

    page = http_get(PIB_RELEASES_PAGE).decode("utf-8", "ignore")

    releases = []

    # The page groups releases under one <h3> per ministry.
    for ministry, block in re.findall(r"<h3[^>]*>(.*?)</h3>(.*?)</ul>", page, re.S):

        links = re.findall(
            r"href='/PressReleaseDetail\.aspx\?PRID=(\d+)'[^>]*>(.*?)</a>",
            block,
            re.S
        )

        for prid, title in links:

            title = strip_tags(title)

            # Some ministries post titles in capitals.
            if title.isupper():
                title = title_case(title)

            releases.append({
                "prid": prid,
                "ministry": strip_tags(ministry),
                "title": title
            })

    return releases[:PIB_MAX_RELEASES]


def pib_release_text(page, title):

    text = trafilatura.extract(page, favor_precision=True) or ""

    lines = []

    for line in text.splitlines():

        line = re.sub(r"(More details at\s*)?https?://\S+", "", line).strip()

        # Drop the repeated title, the "Posted On" block and sign-off codes.
        if not line or line == title or line.startswith("Posted On"):
            continue

        if re.match(r"^\d{1,2} [A-Z]{3} \d{4}", line) or len(line.split()) < 4:
            continue

        lines.append(line)

    return "\n".join(lines)


def pib_posted_at(page):

    match = re.search(r"Posted On:\s*([^<]+?)\s*(?:by|<)", page)

    if not match:
        return ""

    try:
        posted = datetime.strptime(match.group(1).strip(), "%d %b %Y %I:%M%p")

    except ValueError:
        return ""

    return posted.replace(tzinfo=TIMEZONE).isoformat()


def fetch_pib(summarizer, tokenizer, previous):

    cached = {item["id"]: item for item in previous.get("pib", [])}

    releases = []

    for release in pib_release_list():

        release_id = release["prid"]

        if release_id in cached:
            releases.append(cached[release_id])
            continue

        url = PIB_RELEASE_URL.format(release_id)

        try:
            page = http_get(url).decode("utf-8", "ignore")

        except Exception as error:
            print(f"    PIB {release_id} failed: {error}")
            continue

        metadata = trafilatura.extract_metadata(page)

        image = clean_image_url(metadata.image if metadata else "", url)

        # Every release carries the same generic PIB photo; keep real ones only.
        if "/userfiles/" not in image:
            image = ""

        text = pib_release_text(page, release["title"])

        releases.append({
            "id": release_id,
            "ministry": release["ministry"],
            "title": release["title"],
            "summary": summarize(summarizer, tokenizer, text),
            "image": image,
            "url": url,
            "published_at": pib_posted_at(page)
        })

        time.sleep(0.5)

    print(f"  PIB releases: {len(releases)}")

    return releases


# ==========================================
# DAILY FACTS AND ON THIS DAY (WIKIPEDIA)
# ==========================================

def fetch_facts(today):

    featured = get_json(WIKI_FEATURED.format(today))

    facts = []

    for item in featured.get("dyk", []):

        text = clean_text(item.get("text", ""))

        # "... that X was Y?" -> "X was Y."
        text = re.sub(r"^\.\.\.\s*that,?\s+", "", text)
        text = re.sub(r"\?$", ".", text)

        if text:
            facts.append(text[0].upper() + text[1:])

    world = [
        strip_tags(item.get("story", ""))
        for item in featured.get("news", [])
    ]

    print(f"  Facts: {len(facts)} | In the news: {len(world)}")

    return {
        "did_you_know": facts,
        "in_the_news": [text for text in world if text],
        "source": "Wikipedia"
    }


def fetch_on_this_day(today):

    data = get_json(WIKI_ON_THIS_DAY.format(today))

    def entries(key):
        return [
            {"year": item.get("year"), "text": clean_text(item.get("text", ""))}
            for item in data.get(key, [])
            if item.get("text")
        ]

    unique = {}

    for item in entries("selected"):
        unique.setdefault(item["text"], item)

    events = india_first(list(unique.values()))[:ON_THIS_DAY_EVENTS]

    events.sort(key=lambda item: item["year"] or 0, reverse=True)

    born = [item for item in entries("births") if INDIA_WORDS.search(item["text"])]
    died = [item for item in entries("deaths") if INDIA_WORDS.search(item["text"])]

    observances = []

    for item in data.get("holidays", []):

        text = item.get("text", "")

        # Wikipedia lists many saints' feast days; keep national/world days.
        if text.startswith("Christian feast day"):
            continue

        observances.append({"text": clean_text(text.replace("\n", " — "))})

    print(f"  On this day: {len(events)} events, {len(born)} births, {len(observances)} observances")

    return {
        "date": today.strftime("%d %B").lstrip("0"),
        "observances": [item["text"] for item in india_first(observances)],
        "events": events,
        "born": born[:ON_THIS_DAY_PEOPLE],
        "died": died[:ON_THIS_DAY_PEOPLE],
        "source": "Wikipedia"
    }


# ==========================================
# WORD OF THE DAY
# ==========================================

def parse_merriam_webster(item):

    description = item.findtext("description") or ""

    def first(pattern):
        match = re.search(pattern, description, re.S)
        return html.unescape(strip_tags(match.group(1))) if match else ""

    # Innermost <p> blocks, in order.
    paragraphs = [
        html.unescape(strip_tags(block))
        for block in re.findall(r"<p>((?:(?!<p>).)*?)</p>", description, re.S)
    ]

    paragraphs = [
        text for text in paragraphs
        if text and "Word of the Day" not in text and not text.startswith("See the entry")
    ]

    meaning = next((text for text in paragraphs if not text.startswith("//")), "")

    example = next((text[2:].strip() for text in paragraphs if text.startswith("//")), "")

    note = ""

    if "Did you know?" in description:
        note = first(r"Did you know\?</strong>.*?<p>(.*?)</p>")

    return {
        "word": html.unescape(item.findtext("title") or "").strip(),
        "pronunciation": first(r"\\([^\\<]+)\\"),
        "part_of_speech": first(r"<em>([^<]+)</em>\s*<br"),
        "meaning": meaning,
        "example": example,
        "note": note
    }


def parse_wordsmith(item):

    # "quiescency: noun: A state of inactivity or dormancy."
    description = html.unescape(strip_tags(item.findtext("description") or ""))

    parts = [part.strip() for part in description.split(":")]

    return {
        "word": (item.findtext("title") or "").strip(),
        "pronunciation": "",
        "part_of_speech": parts[1] if len(parts) > 2 else "",
        "meaning": parts[-1] if parts else description,
        "example": "",
        "note": ""
    }


def fetch_word():

    for source, url in WORD_FEEDS:

        try:
            items = parse_feed(http_get(url))

            if not items:
                continue

            word = (
                parse_merriam_webster(items[0])
                if source == "Merriam-Webster"
                else parse_wordsmith(items[0])
            )

            if word["word"] and word["meaning"]:
                word["source"] = source
                print(f"  Word of the day: {word['word']} ({source})")
                return word

        except Exception as error:
            print(f"  Word feed failed ({source}): {error}")

    raise RuntimeError("No word of the day available")


# ==========================================
# MOVIE REVIEWS
# ==========================================

def film_language(url):

    slug = url.split("/movie/")[-1].split("/")[0]

    if slug.endswith("-english"):
        return "en"

    if slug.endswith(OTHER_FILM_LANGUAGES):
        return None

    return "hi"


def short_verdict(title):

    # Feed titles read "<tagline> Movie Review: <verdict>"; keep the verdict.
    parts = re.split(r"\s+Movie Review:\s*", clean_text(title), maxsplit=1, flags=re.I)

    return parts[-1].strip()


def parse_review(page, summarizer, tokenizer):

    text = trafilatura.extract(page, favor_precision=True) or ""

    rating = ""
    cast = ""
    director = ""

    body = []

    for line in text.splitlines():

        line = line.strip()

        rating_match = re.search(r"\{\s*([\d.]+)\s*/\s*5\s*\}", line)

        if rating_match and not rating:
            rating = rating_match.group(1)
            continue

        if line.startswith("Star Cast:"):
            cast = line.split(":", 1)[1].strip()
            continue

        if line.startswith("Director:"):
            director = line.split(":", 1)[1].strip()
            continue

        # Section headings like "Maatrubhumi Movie Review Synopsis:"
        if line.endswith(":") and len(line.split()) <= 7:
            continue

        if len(line.split()) >= 4:
            body.append(line)

    return {
        "rating": rating,
        "cast": cast,
        "director": director,
        "summary": summarize(summarizer, tokenizer, "\n".join(body))
    }


def fetch_reviews(summarizer, tokenizer, previous):

    cached = {item["id"]: item for item in previous.get("reviews", [])}

    cutoff = datetime.now(timezone.utc) - timedelta(days=REVIEWS_MAX_DAYS)

    counts = {"en": 0, "hi": 0}

    reviews = []

    for item in parse_feed(http_get(REVIEWS_FEED)):

        url = (item.findtext("link") or "").strip()

        language = film_language(url)

        published = parse_date(item.findtext("pubDate"))

        if not language or counts[language] >= REVIEWS_PER_LANGUAGE:
            continue

        if published and published < cutoff:
            continue

        review_id = make_id(url)

        if review_id in cached:
            review = cached[review_id]
            review["verdict"] = short_verdict(item.findtext("title"))
            reviews.append(review)
            counts[language] += 1
            continue

        try:
            page = http_get(url).decode("utf-8", "ignore")

        except Exception as error:
            print(f"    Review failed: {error}")
            continue

        metadata = trafilatura.extract_metadata(page)

        title = (metadata.title if metadata else "") or ""

        movie = re.split(r"\s+Movie Review", title, flags=re.I)[0]

        # The language tab already says English.
        movie = re.sub(r"\s*\(English\)\s*$", "", movie, flags=re.I).strip()

        details = parse_review(page, summarizer, tokenizer)

        if not movie or not details["summary"]:
            continue

        reviews.append({
            "id": review_id,
            "language": language,
            "movie": movie,
            "verdict": short_verdict(item.findtext("title")),
            **details,
            "image": clean_image_url(metadata.image if metadata else "", url),
            "url": url,
            "source": REVIEWS_SOURCE,
            "published_at": published.isoformat() if published else ""
        })

        counts[language] += 1

        time.sleep(0.5)

    print(f"  Movie reviews: {counts['en']} English, {counts['hi']} Hindi")

    return reviews


# ==========================================
# MAIN PIPELINE
# ==========================================

def main():

    print("\n================================")
    print("      DAILY BRIEF EXTRAS")
    print("================================\n")

    generated_at = datetime.now(TIMEZONE)

    today = generated_at.date()

    previous = load_previous()

    summarizer, tokenizer = setup_summarizer()

    sections = {
        "pib": lambda: fetch_pib(summarizer, tokenizer, previous),
        "facts": lambda: fetch_facts(today),
        "on_this_day": lambda: fetch_on_this_day(today),
        "word": fetch_word,
        "reviews": lambda: fetch_reviews(summarizer, tokenizer, previous)
    }

    output = {"generated_at": generated_at.isoformat()}

    for name, fetch in sections.items():

        try:
            output[name] = fetch()

        except Exception as error:
            # Keep yesterday's section rather than showing nothing.
            print(f"  {name} failed ({error}); keeping previous")
            output[name] = previous.get(name)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)

    print(f"\nOutput file: {OUTPUT_FILE}\n")


if __name__ == "__main__":
    main()
