// ==========================================
// DAILY BRIEF - NEWS DATA
// ==========================================

let newsData = [];

let selectedCategory = "All";

let readStories = new Set();

// ==========================================
// HTML ELEMENTS
// ==========================================

const newsGrid = document.getElementById("newsGrid");
const searchInput = document.getElementById("searchInput");
const sectionTitle = document.getElementById("sectionTitle");
const emptyState = document.getElementById("emptyState");

const totalStories = document.getElementById("totalStories");
const readCount = document.getElementById("readCount");
const progressPercent = document.getElementById("progressPercent");
const progressBar = document.getElementById("progressBar");

const currentDate = document.getElementById("currentDate");
const editionLabel = document.getElementById("editionLabel");
const editionSummary = document.getElementById("editionSummary");
const themeToggle = document.getElementById("themeToggle");
const recapCountdown = document.getElementById("recapCountdown");

let lastGeneratedAt = null;

// ==========================================
// CATEGORY MAPPING
// ==========================================

const categoryNames = {
  national: "National",
  states: "States",
  international: "International",
  business: "Business",
  technology: "Technology",
  sports: "Sports",
  environment: "Environment",
  society: "Society",
};

// ==========================================
// DATE AND READING PROGRESS
// ==========================================

let editionDate = new Date().toLocaleDateString("en-CA");

let storageKey = `dailyBriefRead_${editionDate}`;

// ==========================================
// THEME TOGGLE
// ==========================================

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;

  themeToggle.textContent = theme === "dark" ? "☀" : "☾";

  localStorage.setItem("theme", theme);
}

themeToggle.addEventListener("click", () => {
  const current = document.documentElement.dataset.theme;

  applyTheme(current === "dark" ? "light" : "dark");
});

applyTheme(document.documentElement.dataset.theme || "dark");

// ==========================================
// HELPERS
// ==========================================

function timeAgo(isoDate) {
  if (!isoDate) return "";

  const minutes = Math.floor((Date.now() - new Date(isoDate)) / 60000);

  if (Number.isNaN(minutes)) return "";

  if (minutes < 60) return `${Math.max(minutes, 1)}m ago`;

  const hours = Math.floor(minutes / 60);

  if (hours < 24) return `${hours}h ago`;

  return `${Math.floor(hours / 24)}d ago`;
}

// ==========================================
// NIGHTLY EDITION STATUS
// ==========================================

// Must match the cron in .github/workflows/fetch-news.yml (9:45 PM IST).
const EDITION_UTC_HOUR = 16;
const EDITION_UTC_MINUTE = 15;

const HOUR = 60 * 60 * 1000;
const PREPARING_WINDOW = 3 * HOUR; // give up waiting after this
const LIVE_WINDOW = 3 * HOUR;
const CHECK_EVERY = 2 * 60 * 1000;

let lastEditionCheck = Date.now(); // initial load happens in loadNews()

function latestEditionSlot(now) {
  const slot = new Date(now);

  slot.setUTCHours(EDITION_UTC_HOUR, EDITION_UTC_MINUTE, 0, 0);

  if (slot > now) {
    slot.setUTCDate(slot.getUTCDate() - 1);
  }

  return slot;
}

function getEditionStatus(now) {
  const slot = latestEditionSlot(now);

  const next = new Date(slot);

  next.setUTCDate(next.getUTCDate() + 1);

  if (lastGeneratedAt && lastGeneratedAt >= slot) {
    return now - lastGeneratedAt < LIVE_WINDOW
      ? { state: "live" }
      : { state: "countdown", next };
  }

  if (now - slot < PREPARING_WINDOW) {
    return { state: "preparing" };
  }

  return { state: "countdown", next };
}

async function checkForNewEdition() {
  lastEditionCheck = Date.now();

  try {
    const response = await fetch("./news.json", { cache: "no-cache" });

    if (!response.ok) return;

    const data = await response.json();

    const generated = data.generated_at ? new Date(data.generated_at) : null;

    if (generated && (!lastGeneratedAt || generated > lastGeneratedAt)) {
      await loadNews();
    }
  } catch (error) {
    console.warn("Edition check failed:", error);
  }
}

function updateRecapCountdown() {
  const now = new Date();

  const status = getEditionStatus(now);

  recapCountdown.classList.toggle("live", status.state === "live");

  recapCountdown.classList.toggle("preparing", status.state === "preparing");

  if (status.state === "live") {
    recapCountdown.textContent = "● New edition is live";

    return;
  }

  if (status.state === "preparing") {
    recapCountdown.textContent = "Tonight's edition is being prepared…";

    if (Date.now() - lastEditionCheck >= CHECK_EVERY) {
      checkForNewEdition();
    }

    return;
  }

  const minutes = Math.ceil((status.next - now) / 60000);

  const hours = Math.floor(minutes / 60);

  recapCountdown.textContent = hours
    ? `Next edition in ${hours}h ${minutes % 60}m`
    : `Next edition in ${minutes}m`;
}

// ==========================================
// FALLBACK THUMBNAILS
// ==========================================

// images/fallback/<category>-1.svg ... <category>-5.svg
const FALLBACK_IMAGES_PER_CATEGORY = 5;

// Same story always gets the same image, so it doesn't change on re-render.
function fallbackImage(story) {
  const key = String(story.id || story.headline);

  let hash = 0;

  for (const char of key) {
    hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  }

  const number = (hash % FALLBACK_IMAGES_PER_CATEGORY) + 1;

  const category = story.categoryId || "national";

  return `images/fallback/${category}-${number}.svg`;
}

function setSectionTitle(text) {
  sectionTitle.textContent = text;

  const dot = document.createElement("span");

  dot.className = "title-dot";

  dot.textContent = ".";

  sectionTitle.appendChild(dot);
}

function showGridMessage(text) {
  newsGrid.innerHTML = "";

  const message = document.createElement("p");

  message.className = "news-message";

  message.textContent = text;

  newsGrid.appendChild(message);
}

function clearOldProgress() {
  Object.keys(localStorage)
    .filter((key) => key.startsWith("dailyBriefRead_") && key !== storageKey)
    .forEach((key) => localStorage.removeItem(key));
}

// ==========================================
// FETCH NEWS FROM news.json
// ==========================================

async function loadNews() {
  try {
    showGridMessage("Loading today's news...");

    const response = await fetch("./news.json", { cache: "no-cache" });

    if (!response.ok) {
      throw new Error("Unable to fetch news.json");
    }

    const data = await response.json();

    // Use the edition date generated by Python.
    editionDate = data.edition_date || editionDate;

    storageKey = `dailyBriefRead_${editionDate}`;

    clearOldProgress();

    // Load reading progress for this edition.
    readStories = new Set(JSON.parse(localStorage.getItem(storageKey) || "[]"));

    // Flatten category-wise stories into one array.
    newsData = (data.categories || []).flatMap((category) => {
      return (category.stories || []).map((story) => ({
        id: story.id,

        category: categoryNames[category.id] || category.name,

        categoryId: category.id,

        headline: story.headline || "",

        source: story.source || "Unknown source",

        link: story.url || "#",

        publishedAt: story.published_at || "",

        summary: story.summary || "",

        image: story.image || "",
      }));
    });

    // Edition date, weekday and update time.
    const edition = new Date(editionDate + "T00:00:00");

    let dateText = edition.toLocaleDateString("en-IN", {
      day: "numeric",
      month: "short",
      year: "numeric",
    });

    if (data.generated_at) {
      lastGeneratedAt = new Date(data.generated_at);

      updateRecapCountdown();

      const updated = new Date(data.generated_at).toLocaleTimeString("en-IN", {
        hour: "numeric",
        minute: "2-digit",
      });

      dateText += ` · Updated ${updated}`;
    }

    currentDate.textContent = dateText;

    editionLabel.textContent = `${edition
      .toLocaleDateString("en-IN", { weekday: "long" })
      .toUpperCase()} EDITION · INDIA`;

    editionSummary.textContent = `${(data.categories || []).length} categories · ${newsData.length} stories`;

    // Render news.
    renderNews();
  } catch (error) {
    console.error("News loading error:", error);

    emptyState.hidden = true;

    setSectionTitle("News unavailable");

    editionSummary.textContent = "Edition unavailable";

    showGridMessage("Unable to load today's news. Please try again later.");
  }
}

// ==========================================
// UPDATE DASHBOARD STATISTICS
// ==========================================

function updateStats() {
  const total = newsData.length;

  // Remove IDs of stories no longer present.
  readStories = new Set(
    [...readStories].filter((id) => newsData.some((story) => story.id === id)),
  );

  const completed = newsData.filter((story) =>
    readStories.has(story.id),
  ).length;

  const percentage = total ? Math.round((completed / total) * 100) : 0;

  totalStories.textContent = total;

  readCount.textContent = completed;

  progressPercent.textContent = `${percentage}%`;

  progressBar.style.width = `${percentage}%`;

  localStorage.setItem(storageKey, JSON.stringify([...readStories]));
}

// ==========================================
// BUILD ONE NEWS CARD
// ==========================================

function createCard(story, index) {
  const isRead = readStories.has(story.id);

  const card = document.createElement("article");

  card.className = `news-card ${isRead ? "is-read" : ""}`;

  // Card top
  const top = document.createElement("div");

  top.className = "card-top";

  const category = document.createElement("span");

  category.className = "news-category";

  category.textContent = story.category;

  const number = document.createElement("span");

  number.className = "story-number";

  number.textContent = `#${String(index + 1).padStart(2, "0")}`;

  top.append(category, number);

  // Headline
  const headline = document.createElement("h3");

  headline.textContent = story.headline;

  headline.title = story.headline;

  // Summary (hidden until toggled)
  let summaryText = null;

  if (story.summary) {
    summaryText = document.createElement("p");

    summaryText.className = "news-summary";

    summaryText.textContent = story.summary;

    summaryText.hidden = true;
  }

  // Metadata
  const meta = document.createElement("div");

  meta.className = "news-meta";

  const source = document.createElement("span");

  source.className = "news-source";

  const ago = timeAgo(story.publishedAt);

  source.textContent = ago ? `${story.source} · ${ago}` : story.source;

  // Actions
  const actions = document.createElement("div");

  actions.className = "card-actions";

  // Summary button
  let summaryButton = null;

  if (summaryText) {
    summaryButton = document.createElement("button");

    summaryButton.className = "summary-btn";

    summaryButton.textContent = "≡ Summary";

    summaryButton.setAttribute("aria-expanded", "false");

    summaryButton.addEventListener("click", () => {
      summaryText.hidden = !summaryText.hidden;

      summaryButton.textContent = summaryText.hidden ? "≡ Summary" : "✕ Hide";

      summaryButton.setAttribute("aria-expanded", String(!summaryText.hidden));
    });
  }

  // Read article link
  const readLink = document.createElement("a");

  readLink.className = "read-more";

  readLink.textContent = "Read ↗";

  readLink.href = story.link;

  if (story.link === "#") {
    readLink.addEventListener("click", (event) => {
      event.preventDefault();
    });
  } else {
    readLink.target = "_blank";

    readLink.rel = "noopener noreferrer";
  }

  // Mark as read button
  const markButton = document.createElement("button");

  markButton.className = `mark-read ${isRead ? "done" : ""}`;

  markButton.textContent = isRead ? "✓ Read" : "+ Mark read";

  markButton.setAttribute("aria-pressed", String(isRead));

  markButton.addEventListener("click", () => {
    toggleRead(story.id);
  });

  actions.append(...[summaryButton, readLink, markButton].filter(Boolean));

  meta.append(source, actions);

  // Thumbnail: article image, or a category fallback if missing/broken
  const thumb = document.createElement("div");

  thumb.className = "news-thumb";

  const img = document.createElement("img");

  const fallback = fallbackImage(story);

  img.src = story.image || fallback;

  img.alt = "";

  img.loading = "lazy";

  img.decoding = "async";

  img.referrerPolicy = "no-referrer";

  img.addEventListener("error", () => {
    if (img.src.endsWith(fallback)) {
      thumb.remove();

      return;
    }

    img.src = fallback;
  });

  thumb.appendChild(img);

  card.append(thumb, top, headline, ...[summaryText, meta].filter(Boolean));

  return card;
}

// ==========================================
// RENDER NEWS CARDS
// ==========================================

function renderNews() {
  const searchTerm = searchInput.value.trim().toLowerCase();

  const filteredNews = newsData.filter((story) => {
    const matchesCategory =
      selectedCategory === "All" || story.category === selectedCategory;

    const matchesSearch =
      story.headline.toLowerCase().includes(searchTerm) ||
      story.category.toLowerCase().includes(searchTerm) ||
      story.source.toLowerCase().includes(searchTerm) ||
      story.summary.toLowerCase().includes(searchTerm);

    return matchesCategory && matchesSearch;
  });

  newsGrid.innerHTML = "";

  setSectionTitle(
    selectedCategory === "All"
      ? "Today's briefing"
      : selectedCategory + " briefing",
  );

  emptyState.hidden = filteredNews.length > 0;

  filteredNews.forEach((story, index) => {
    newsGrid.appendChild(createCard(story, index));
  });

  updateStats();
}

// ==========================================
// TOGGLE READING STATUS
// ==========================================

function toggleRead(id) {
  if (readStories.has(id)) {
    readStories.delete(id);
  } else {
    readStories.add(id);
  }

  localStorage.setItem(storageKey, JSON.stringify([...readStories]));

  renderNews();
}

// ==========================================
// SIDEBAR CATEGORY NAVIGATION
// ==========================================

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => {
    selectedCategory = button.dataset.category;

    document.querySelectorAll(".nav-item").forEach((item) => {
      item.classList.remove("active");

      item.removeAttribute("aria-current");
    });

    button.classList.add("active");

    button.setAttribute("aria-current", "true");

    renderNews();
  });
});

// ==========================================
// SEARCH
// ==========================================

searchInput.addEventListener("input", renderNews);

// ==========================================
// INITIALIZE WEBSITE
// ==========================================

updateRecapCountdown();

setInterval(updateRecapCountdown, 60000);

loadNews();
