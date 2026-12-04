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

const emptyTitle = document.getElementById("emptyTitle");
const emptyText = document.getElementById("emptyText");

const languageTabs = document.getElementById("languageTabs");
const unlockDialog = document.getElementById("unlockDialog");
const unlockForm = document.getElementById("unlockForm");
const unlockPassword = document.getElementById("unlockPassword");
const unlockRemember = document.getElementById("unlockRemember");
const unlockError = document.getElementById("unlockError");
const unlockButton = document.getElementById("unlockButton");
const readerDialog = document.getElementById("readerDialog");
const readerBody = document.getElementById("readerBody");
const readerMeta = document.getElementById("readerMeta");
const readerTitle = document.getElementById("readerTitle");
const readerText = document.getElementById("readerText");
const readerCredit = document.getElementById("readerCredit");

let lastGeneratedAt = null;

// ==========================================
// EDITORIALS DATA
// ==========================================

let editorials = [];

let editorialsLoaded = false;

let contentLanguage = "en";

// Encrypted texts and the key derived from the password (never the password).
let editorialLock = null;
let editorialTexts = null;
let editorialSeed = null;
let pendingEditorial = null;

const EDITORIAL_KEY_STORAGE = "dailyBriefEditorialKey";

// ==========================================
// DAILY GK AND MOVIE REVIEWS DATA (extras.json)
// ==========================================

let extras = null;

let extrasLoaded = false;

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

      loadEditorials();

      loadExtras();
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

// Sections outside the news edition (e.g. PIB) pass { trackReading: false }
// so they don't count towards today's reading progress.
function createCard(story, index, { trackReading = true } = {}) {
  const isRead = trackReading && readStories.has(story.id);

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

  actions.append(
    ...[summaryButton, readLink, trackReading && markButton].filter(Boolean),
  );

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
  const renderSection = SECTION_VIEWS[selectedCategory];

  languageTabs.hidden = !LANGUAGE_SECTIONS.includes(selectedCategory);

  searchInput.placeholder = renderSection
    ? "⌕  Search this section..."
    : "⌕  Search stories...";

  if (renderSection) {
    emptyState.hidden = true;

    renderSection();

    return;
  }

  emptyTitle.textContent = "No stories found";

  emptyText.textContent = "Try a different search or category.";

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
// EDITORIALS: UNLOCKING
// ==========================================

// editorials.json is locked with a key pair derived from the password
// (PBKDF2 -> X25519). Only the public half is in the repo; the browser
// rebuilds the private half from the password typed here.

// DER header that wraps a raw 32-byte X25519 private key as PKCS#8.
const X25519_PKCS8_PREFIX = [
  0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x04,
  0x22, 0x04, 0x20,
];

const textEncoder = new TextEncoder();

function fromBase64(text) {
  return Uint8Array.from(atob(text), (char) => char.charCodeAt(0));
}

function toBase64(bytes) {
  return btoa(String.fromCharCode(...bytes));
}

async function deriveSeed(password, lock) {
  const passwordKey = await crypto.subtle.importKey(
    "raw",
    textEncoder.encode(password),
    "PBKDF2",
    false,
    ["deriveBits"],
  );

  const bits = await crypto.subtle.deriveBits(
    {
      name: "PBKDF2",
      hash: "SHA-256",
      salt: textEncoder.encode(lock.kdf_salt),
      iterations: lock.kdf_iterations,
    },
    passwordKey,
    256,
  );

  return new Uint8Array(bits);
}

async function decryptEditorials(seed, lock) {
  const privateKey = await crypto.subtle.importKey(
    "pkcs8",
    new Uint8Array([...X25519_PKCS8_PREFIX, ...seed]),
    { name: "X25519" },
    false,
    ["deriveBits"],
  );

  const publicKey = await crypto.subtle.importKey(
    "raw",
    fromBase64(lock.ephemeral_public_key),
    { name: "X25519" },
    false,
    [],
  );

  const shared = await crypto.subtle.deriveBits(
    { name: "X25519", public: publicKey },
    privateKey,
    256,
  );

  const sharedKey = await crypto.subtle.importKey(
    "raw",
    shared,
    "HKDF",
    false,
    ["deriveKey"],
  );

  const aesKey = await crypto.subtle.deriveKey(
    {
      name: "HKDF",
      hash: "SHA-256",
      salt: textEncoder.encode(lock.kdf_salt),
      info: textEncoder.encode(lock.hkdf_info),
    },
    sharedKey,
    { name: "AES-GCM", length: 256 },
    false,
    ["decrypt"],
  );

  const plain = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: fromBase64(lock.iv) },
    aesKey,
    fromBase64(lock.ciphertext),
  );

  return JSON.parse(new TextDecoder().decode(plain));
}

function savedSeed() {
  const saved = localStorage.getItem(EDITORIAL_KEY_STORAGE);

  return saved ? fromBase64(saved) : null;
}

// ==========================================
// EDITORIALS: LOADING
// ==========================================

async function loadEditorials() {
  try {
    const response = await fetch("./editorials.json", { cache: "no-cache" });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const data = await response.json();

    editorials = data.items || [];

    editorialLock = data.locked || null;

    editorialTexts = null;

    // Re-open with the remembered key, so the password is asked only once.
    const seed = editorialSeed || savedSeed();

    if (seed && editorialLock) {
      try {
        editorialTexts = await decryptEditorials(seed, editorialLock);

        editorialSeed = seed;
      } catch {
        localStorage.removeItem(EDITORIAL_KEY_STORAGE);

        editorialSeed = null;
      }
    }
  } catch (error) {
    console.warn("Editorials unavailable:", error);

    editorials = [];
  }

  editorialsLoaded = true;

  if (selectedCategory === "Editorials") {
    renderNews();
  }
}

// ==========================================
// EDITORIALS: CARDS
// ==========================================

function createEditorialCard(item, index) {
  const card = document.createElement("article");

  card.className = "news-card editorial-card";

  card.lang = item.language;

  const top = document.createElement("div");

  top.className = "card-top";

  const source = document.createElement("span");

  source.className = "news-category";

  source.textContent = item.source;

  const number = document.createElement("span");

  number.className = "story-number";

  number.textContent = `#${String(index + 1).padStart(2, "0")}`;

  top.append(source, number);

  const title = document.createElement("h3");

  title.textContent = item.title;

  title.title = item.title;

  const meta = document.createElement("div");

  meta.className = "news-meta";

  const info = document.createElement("span");

  info.className = "news-source";

  const ago = timeAgo(item.published_at);

  const minutes =
    item.language === "hi"
      ? `${item.read_minutes} मिनट पढ़ें`
      : `${item.read_minutes} min read`;

  info.textContent = ago ? `${minutes} · ${ago}` : minutes;

  const readButton = document.createElement("button");

  readButton.className = "read-btn";

  readButton.textContent = editorialTexts ? "Read →" : "🔒 Read";

  readButton.addEventListener("click", () => openEditorial(item));

  meta.append(info, readButton);

  card.append(top, title, meta);

  return card;
}

function updateLanguageTabs(items) {
  languageTabs.querySelectorAll(".lang-tab").forEach((tab) => {
    const count = items.filter(
      (item) => item.language === tab.dataset.language,
    ).length;

    const label = tab.dataset.language === "hi" ? "हिंदी" : "English";

    tab.textContent = count ? `${label} · ${count}` : label;
  });
}

function renderEditorials() {
  const searchTerm = searchInput.value.trim().toLowerCase();

  const items = editorials.filter(
    (item) =>
      item.language === contentLanguage &&
      (item.title.toLowerCase().includes(searchTerm) ||
        item.source.toLowerCase().includes(searchTerm)),
  );

  newsGrid.innerHTML = "";

  setSectionTitle(
    contentLanguage === "hi" ? "आज के संपादकीय" : "Today's editorials",
  );

  updateLanguageTabs(editorials);

  if (!editorialsLoaded || !editorials.length) {
    emptyState.hidden = true;

    showGridMessage(
      editorialsLoaded
        ? "Editorials will appear with tonight's edition."
        : "Loading editorials...",
    );

    return;
  }

  emptyTitle.textContent = "No editorials found";

  emptyText.textContent = "Try a different search or language.";

  emptyState.hidden = items.length > 0;

  items.forEach((item, index) => {
    newsGrid.appendChild(createEditorialCard(item, index));
  });
}

languageTabs.querySelectorAll(".lang-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    contentLanguage = tab.dataset.language;

    languageTabs.querySelectorAll(".lang-tab").forEach((other) => {
      other.classList.toggle("active", other === tab);

      other.setAttribute("aria-selected", String(other === tab));
    });

    renderNews();
  });
});

// ==========================================
// EDITORIALS: UNLOCK AND READER POP-UPS
// ==========================================

function openEditorial(item) {
  if (editorialTexts) {
    showReader(item);

    return;
  }

  pendingEditorial = item;

  unlockError.textContent = "";

  unlockDialog.showModal();

  unlockPassword.focus();
}

function showReader(item) {
  const paragraphs = editorialTexts[item.id] || [];

  readerDialog.lang = item.language;

  readerMeta.textContent =
    item.language === "hi"
      ? `${item.source} · ${item.read_minutes} मिनट`
      : `${item.source} · ${item.read_minutes} min read`;

  readerTitle.textContent = item.title;

  readerText.replaceChildren(
    ...paragraphs.map((text) => {
      const paragraph = document.createElement("p");

      paragraph.textContent = text;

      return paragraph;
    }),
  );

  readerCredit.textContent =
    item.language === "hi" ? `स्रोत: ${item.source}` : `Source: ${item.source}`;

  readerDialog.showModal();

  readerBody.scrollTop = 0;
}

unlockForm.addEventListener("submit", async (event) => {
  event.preventDefault();

  unlockError.textContent = "";

  unlockButton.disabled = true;

  unlockButton.textContent = "Unlocking…";

  try {
    const seed = await deriveSeed(unlockPassword.value, editorialLock);

    editorialTexts = await decryptEditorials(seed, editorialLock);

    editorialSeed = seed;

    if (unlockRemember.checked) {
      localStorage.setItem(EDITORIAL_KEY_STORAGE, toBase64(seed));
    }

    unlockPassword.value = "";

    const item = pendingEditorial;

    unlockDialog.close();

    renderNews();

    if (item) {
      showReader(item);
    }
  } catch (error) {
    unlockError.textContent =
      error.name === "NotSupportedError"
        ? "This browser can't unlock editorials. Please update it."
        : "Wrong password. Try again.";

    unlockPassword.select();
  } finally {
    unlockButton.disabled = false;

    unlockButton.textContent = "Unlock";
  }
});

unlockDialog.addEventListener("close", () => {
  pendingEditorial = null;
});

// Close with ✕, Esc (built into <dialog>) or a click on the backdrop.
document.querySelectorAll("dialog").forEach((dialog) => {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      dialog.close();
    }
  });

  dialog.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => dialog.close());
  });
});

// ==========================================
// DAILY GK AND MOVIE REVIEWS
// ==========================================

async function loadExtras() {
  try {
    const response = await fetch("./extras.json", { cache: "no-cache" });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    extras = await response.json();
  } catch (error) {
    console.warn("Extras unavailable:", error);

    extras = null;
  }

  extrasLoaded = true;

  if (SECTION_VIEWS[selectedCategory] && selectedCategory !== "Editorials") {
    renderNews();
  }
}

function element(tag, className, text) {
  const node = document.createElement(tag);

  if (className) node.className = className;

  if (text !== undefined) node.textContent = text;

  return node;
}

function matchesSearch(...texts) {
  const term = searchInput.value.trim().toLowerCase();

  return (
    !term || texts.some((text) => (text || "").toLowerCase().includes(term))
  );
}

// Returns the section's data, or shows a loading/empty message and returns null.
function startSection(title, key) {
  newsGrid.innerHTML = "";

  setSectionTitle(title);

  if (!extrasLoaded) {
    showGridMessage("Loading...");

    return null;
  }

  const data = extras && extras[key];

  const isEmpty = !data || (Array.isArray(data) && !data.length);

  if (isEmpty) {
    showGridMessage("This section will appear with tonight's edition.");

    return null;
  }

  return data;
}

function showNoMatches(count) {
  emptyTitle.textContent = "Nothing found";

  emptyText.textContent = "Try a different search.";

  emptyState.hidden = count > 0;
}

function sectionHeading(text) {
  return element("h3", "section-heading", text);
}

// PIB releases use the same card as news stories.
function renderPib() {
  const releases = startSection("PIB releases", "pib");

  if (!releases) return;

  const items = releases.filter((item) =>
    matchesSearch(item.title, item.ministry, item.summary),
  );

  items.forEach((item, index) => {
    const story = {
      id: `pib-${item.id}`,
      category: item.ministry,
      categoryId: "pib",
      headline: item.title,
      source: "PIB",
      link: item.url,
      publishedAt: item.published_at,
      summary: item.summary || "",
      image: item.image,
    };

    newsGrid.appendChild(createCard(story, index, { trackReading: false }));
  });

  showNoMatches(items.length);
}

function renderFacts() {
  const facts = startSection("Daily facts", "facts");

  if (!facts) return;

  const groups = [
    ["💡 Did you know?", facts.did_you_know || []],
    ["🌍 In the world news", facts.in_the_news || []],
  ];

  let shown = 0;

  groups.forEach(([heading, list]) => {
    const items = list.filter((text) => matchesSearch(text));

    if (!items.length) return;

    newsGrid.appendChild(sectionHeading(heading));

    items.forEach((text, index) => {
      const card = element("article", "fact-card");

      card.append(
        element("span", "fact-number", String(index + 1).padStart(2, "0")),
        element("p", "", text),
      );

      newsGrid.appendChild(card);
    });

    shown += items.length;
  });

  if (shown) {
    newsGrid.appendChild(
      element("p", "section-credit", `Source: ${facts.source}`),
    );
  }

  showNoMatches(shown);
}

function renderOnThisDay() {
  const day = startSection("On this day", "on_this_day");

  if (!day) return;

  setSectionTitle(`On this day · ${day.date}`);

  let shown = 0;

  const observances = (day.observances || []).filter((text) =>
    matchesSearch(text),
  );

  if (observances.length) {
    const panel = element("section", "gk-panel");

    panel.appendChild(element("h3", "", "🎉 Observed today"));

    const chips = element("div", "chips");

    observances.forEach((text) =>
      chips.appendChild(element("span", "chip", text)),
    );

    panel.appendChild(chips);

    newsGrid.appendChild(panel);

    shown += observances.length;
  }

  const timeline = (heading, entries) => {
    const items = (entries || []).filter((item) =>
      matchesSearch(item.text, String(item.year)),
    );

    if (!items.length) return;

    const panel = element("section", "gk-panel");

    panel.appendChild(element("h3", "", heading));

    const list = element("ol", "timeline");

    items.forEach((item) => {
      const row = element("li");

      row.append(
        element("span", "timeline-year", item.year),
        element("p", "", item.text),
      );

      list.appendChild(row);
    });

    panel.appendChild(list);

    newsGrid.appendChild(panel);

    shown += items.length;
  };

  timeline("📜 Events in history", day.events);

  timeline("🎂 Born on this day", day.born);

  timeline("🕯 Remembered today", day.died);

  if (shown) {
    newsGrid.appendChild(
      element("p", "section-credit", `Source: ${day.source}`),
    );
  }

  showNoMatches(shown);
}

function renderWord() {
  const word = startSection("Word of the day", "word");

  if (!word) return;

  const card = element("article", "word-card");

  card.appendChild(element("h3", "word-title", word.word));

  const details = [
    word.pronunciation && `\\${word.pronunciation}\\`,
    word.part_of_speech,
  ]
    .filter(Boolean)
    .join(" · ");

  if (details) card.appendChild(element("p", "word-details", details));

  card.appendChild(element("p", "word-meaning", word.meaning));

  if (word.example) {
    card.appendChild(
      element("blockquote", "word-example", `“${word.example}”`),
    );
  }

  if (word.note) {
    card.appendChild(element("h4", "", "Did you know?"));

    card.appendChild(element("p", "word-note", word.note));
  }

  card.appendChild(element("p", "section-credit", `Source: ${word.source}`));

  newsGrid.appendChild(card);
}

function createReviewCard(review, index) {
  const card = element("article", "news-card review-card");

  const thumb = element("div", "news-thumb");

  const img = document.createElement("img");

  const fallback = fallbackImage({ id: review.id, categoryId: "movies" });

  img.src = review.image || fallback;

  img.alt = "";

  img.loading = "lazy";

  img.referrerPolicy = "no-referrer";

  img.addEventListener("error", () => {
    if (img.src.endsWith(fallback)) {
      thumb.remove();

      return;
    }

    img.src = fallback;
  });

  thumb.appendChild(img);

  const top = element("div", "card-top");

  top.append(
    element(
      "span",
      "review-rating",
      review.rating ? `★ ${review.rating} / 5` : "Review",
    ),
    element("span", "story-number", `#${String(index + 1).padStart(2, "0")}`),
  );

  const title = element("h3", "", review.movie);

  title.title = review.movie;

  const credits = [review.cast, review.director && `Dir. ${review.director}`]
    .filter(Boolean)
    .join(" · ");

  const meta = element("div", "news-meta");

  const ago = timeAgo(review.published_at);

  meta.appendChild(
    element(
      "span",
      "news-source",
      ago ? `${review.source} · ${ago}` : review.source,
    ),
  );

  card.append(
    thumb,
    top,
    title,
    ...(credits ? [element("p", "review-credits", credits)] : []),
    element("p", "review-verdict", review.verdict),
    element("p", "review-summary", review.summary),
    meta,
  );

  return card;
}

function renderReviews() {
  const reviews = startSection(
    contentLanguage === "hi" ? "Hindi movie reviews" : "English movie reviews",
    "reviews",
  );

  updateLanguageTabs((extras && extras.reviews) || []);

  if (!reviews) return;

  const items = reviews.filter(
    (review) =>
      review.language === contentLanguage &&
      matchesSearch(review.movie, review.cast, review.director, review.verdict),
  );

  items.forEach((review, index) => {
    newsGrid.appendChild(createReviewCard(review, index));
  });

  showNoMatches(items.length);
}

const SECTION_VIEWS = {
  PIB: renderPib,
  Facts: renderFacts,
  OnThisDay: renderOnThisDay,
  Word: renderWord,
  Editorials: renderEditorials,
  Reviews: renderReviews,
};

const LANGUAGE_SECTIONS = ["Editorials", "Reviews"];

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

loadEditorials();

loadExtras();
