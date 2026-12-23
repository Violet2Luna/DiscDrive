const $ = (id) => document.getElementById(id);
const NODE_MIME = "application/x-discdrive-node";

const dom = {
  menuBtn: $("menuBtn"),
  closeSidebar: $("closeSidebar"),
  sidebar: $("sidebar"),
  scrim: $("scrim"),
  searchInput: $("searchInput"),
  clearSearch: $("clearSearch"),
  themeBtn: $("themeBtn"),
  statsBtn: $("statsBtn"),
  newFolderBtn: $("newFolderBtn"),
  uploadBtn: $("uploadBtn"),
  fabUpload: $("fabUpload"),
  appBar: document.querySelector(".app-bar"),
  setupBanner: $("setupBanner"),
  openSetupBtn: $("openSetupBtn"),
  keyBackupBanner: $("keyBackupBanner"),
  keyBackupPath: $("keyBackupPath"),
  dismissKeyBanner: $("dismissKeyBanner"),
  setupDialog: $("setupDialog"),
  setupForm: $("setupForm"),
  setupKeyPath: $("setupKeyPath"),
  setupKeyMessage: $("setupKeyMessage"),
  setupKeyAck: $("setupKeyAck"),
  setupWebhooks: $("setupWebhooks"),
  setupBotToken: $("setupBotToken"),
  setupToggleToken: $("setupToggleToken"),
  setupVideoEncoder: $("setupVideoEncoder"),
  setupError: $("setupError"),
  setupEnvPath: $("setupEnvPath"),
  setupSubmit: $("setupSubmit"),
  breadcrumbs: $("breadcrumbs"),
  gridViewBtn: $("gridViewBtn"),
  listViewBtn: $("listViewBtn"),
  sortBtn: $("sortBtn"),
  sortLabel: $("sortLabel"),
  selectionBar: $("selectionBar"),
  selectionCount: $("selectionCount"),
  downloadSelected: $("downloadSelected"),
  moveSelected: $("moveSelected"),
  deleteSelected: $("deleteSelected"),
  clearSelection: $("clearSelection"),
  searchSummary: $("searchSummary"),
  dropZone: $("dropZone"),
  dropOverlay: $("dropOverlay"),
  loadingState: $("loadingState"),
  loadingText: $("loadingText"),
  fileArea: $("fileArea"),
  emptyState: $("emptyState"),
  emptyTitle: $("emptyTitle"),
  emptyText: $("emptyText"),
  emptyUpload: $("emptyUpload"),
  emptyFolder: $("emptyFolder"),
  uploadPanel: $("uploadPanel"),
  uploadTitle: $("uploadTitle"),
  uploadToggle: $("uploadToggle"),
  uploadClear: $("uploadClear"),
  uploadList: $("uploadList"),
  snackbar: $("snackbar"),
  snackbarText: $("snackbarText"),
  snackbarAction: $("snackbarAction"),
  tooltip: $("tooltip"),
  contextMenu: $("contextMenu"),
  sortMenu: $("sortMenu"),
  folderDialog: $("folderDialog"),
  folderForm: $("folderForm"),
  folderName: $("folderName"),
  renameDialog: $("renameDialog"),
  renameForm: $("renameForm"),
  renameName: $("renameName"),
  moveDialog: $("moveDialog"),
  moveForm: $("moveForm"),
  moveBreadcrumbs: $("moveBreadcrumbs"),
  moveList: $("moveList"),
  deleteDialog: $("deleteDialog"),
  deleteText: $("deleteText"),
  deleteConfirm: $("deleteConfirm"),
  statsDialog: $("statsDialog"),
  statsContent: $("statsContent"),
  previewDialog: $("previewDialog"),
  previewIcon: $("previewIcon"),
  previewName: $("previewName"),
  previewMeta: $("previewMeta"),
  previewDownload: $("previewDownload"),
  previewBody: $("previewBody"),
  fileInput: $("fileInput"),
  storageBadge: $("storageBadge"),
  storageText: $("storageText"),
  storageBarWrap: $("storageBarWrap"),
  storageBar: $("storageBar"),
  storageDetails: $("storageDetails"),
  appVersion: $("appVersion"),
};

const navItems = Array.from(document.querySelectorAll(".nav-item[data-nav]"));

const state = {
  config: null,
  folderId: "root",
  currentFolder: null,
  path: [],
  items: [],
  selected: new Set(),
  view: storeGet("discdrive-view", "grid"),
  sort: storeGet("discdrive-sort", "name"),
  search: "",
  searchResults: null,
  stats: null,
  contextNode: null,
  renameTarget: null,
  moveTargets: [],
  moveFolderId: "root",
  movePath: [],
  deleteTargets: [],
  uploads: new Map(),
  uploadSeq: 0,
  activeUploads: 0,
  snackbarTimer: null,
};

let folderToken = 0;
let searchToken = 0;
let previewToken = 0;
let searchTimer = null;
let dragDepth = 0;
let uploadRenderQueued = false;

/* -- Small helpers -------------------------------------------------------- */

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function iconEl(name) {
  const icon = document.createElement("i");
  icon.textContent = name;
  icon.setAttribute("aria-hidden", "true");
  return icon;
}

function storeGet(key, fallback) {
  try {
    return localStorage.getItem(key) || fallback;
  } catch (error) {
    return fallback;
  }
}

function storeSet(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (error) {
    /* private mode */
  }
}

function formatBytes(value) {
  const number = Number(value) || 0;
  if (number < 1024) return `${number} B`;
  const units = ["KB", "MB", "GB", "TB", "PB"];
  let size = number / 1024;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size.toFixed(1)} ${units[index]}`;
}

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

const dateFormatter = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "numeric",
});

const dateTimeFormatter = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : dateFormatter.format(date);
}

function formatDateTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : dateTimeFormatter.format(date);
}

function fileExtension(name) {
  const clean = String(name || "");
  const dot = clean.lastIndexOf(".");
  return dot >= 0 ? clean.slice(dot + 1).toLowerCase() : "";
}

const IMAGE_EXTENSIONS = new Set([
  "jpg", "jpeg", "png", "gif", "webp", "svg", "bmp", "ico", "avif", "jxl",
  "heic", "heif", "tif", "tiff",
]);
const VIDEO_EXTENSIONS = new Set([
  "mp4", "m4v", "mov", "webm", "mkv", "avi", "flv", "wmv", "ogv", "mpg",
  "mpeg", "3gp",
]);
const AUDIO_EXTENSIONS = new Set([
  "mp3", "wav", "ogg", "flac", "aac", "m4a", "opus", "wma",
]);
const CODE_EXTENSIONS = new Set([
  "js", "mjs", "ts", "tsx", "jsx", "py", "json", "html", "css", "sh", "go",
  "rs", "java", "c", "cpp", "h", "toml", "yaml", "yml", "xml", "sql",
]);
const TEXT_FILE_EXTENSIONS = new Set([
  "txt", "md", "log", "csv", "ini", "conf", "srt", "vtt", "ass", "ssa", "sub",
]);

function itemType(item) {
  if (item.kind === "folder") return "folder";
  const mime = (item.mime || "").toLowerCase();
  const extension = fileExtension(item.name);
  if (mime.startsWith("image/")) return "image";
  if (mime.startsWith("video/")) return "video";
  if (mime.startsWith("audio/")) return "audio";
  if (mime === "application/pdf") return "pdf";
  if (mime.startsWith("text/")) return "text";
  if (IMAGE_EXTENSIONS.has(extension)) return "image";
  if (VIDEO_EXTENSIONS.has(extension)) return "video";
  if (AUDIO_EXTENSIONS.has(extension)) return "audio";
  if (extension === "pdf") return "pdf";
  if (["zip", "rar", "7z", "tar", "gz", "xz", "bz2", "zst"].includes(extension)) return "archive";
  if (CODE_EXTENSIONS.has(extension)) return "code";
  if (TEXT_FILE_EXTENSIONS.has(extension)) return "text";
  return "file";
}

const ICONS = {
  folder: "folder",
  image: "image",
  video: "movie",
  audio: "audio_file",
  pdf: "picture_as_pdf",
  archive: "folder_zip",
  code: "code",
  text: "description",
  file: "draft",
};

function iconFor(item) {
  return ICONS[itemType(item)] || ICONS.file;
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

function sortItems(items) {
  const list = items.slice();
  list.sort((a, b) => {
    const aFolder = a.kind === "folder" ? 0 : 1;
    const bFolder = b.kind === "folder" ? 0 : 1;
    if (aFolder !== bFolder) return aFolder - bFolder;
    if (state.sort === "modified") {
      const diff = new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
      if (diff) return diff;
    } else if (state.sort === "size") {
      if (a.kind !== "folder" && b.kind !== "folder") {
        const diff = Number(b.size) - Number(a.size);
        if (diff) return diff;
      }
    } else if (state.sort === "type") {
      const diff = itemType(a).localeCompare(itemType(b));
      if (diff) return diff;
    }
    return collator.compare(a.name, b.name);
  });
  return list;
}

function itemSubtitle(item, searching) {
  if (searching && item.path) {
    const parts = item.path.split("/");
    const parents = parts.slice(1, -1);
    return parents.length ? `My Drive / ${parents.join(" / ")}` : "My Drive";
  }
  if (item.kind === "folder") return "Folder";
  return `${formatBytes(item.size)} · ${formatDate(item.updated_at)}`;
}

/* -- API ------------------------------------------------------------------ */

async function readError(response) {
  try {
    const data = await response.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((entry) => entry.msg || JSON.stringify(entry)).join("; ");
    }
    if (data.detail) return JSON.stringify(data.detail);
  } catch (error) {
    /* not JSON */
  }
  return response.statusText || `HTTP ${response.status}`;
}

async function api(path, options = {}) {
  const headers = Object.assign({ Accept: "application/json" }, options.headers || {});
  const response = await fetch(
    path,
    Object.assign({ cache: "no-store" }, options, { headers }),
  );
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  if (response.status === 204) return null;
  const type = response.headers.get("content-type") || "";
  if (!type.includes("application/json")) return null;
  return response.json();
}

/* -- Snackbar ------------------------------------------------------------- */

function showSnackbar(message, options = {}) {
  window.clearTimeout(state.snackbarTimer);
  dom.snackbarText.textContent = message;
  if (options.action && options.onAction) {
    dom.snackbarAction.textContent = options.action;
    dom.snackbarAction.classList.remove("hidden");
    dom.snackbarAction.onclick = () => {
      dom.snackbarAction.classList.add("hidden");
      options.onAction();
    };
  } else {
    dom.snackbarAction.classList.add("hidden");
    dom.snackbarAction.onclick = null;
  }
  dom.snackbar.classList.remove("hidden");
  state.snackbarTimer = window.setTimeout(
    () => dom.snackbar.classList.add("hidden"),
    options.duration || 4200,
  );
}

/* -- Theme and sidebar ---------------------------------------------------- */

function updateThemeIcon() {
  const dark = window.DiscDriveTheme.isDark();
  const icon = dom.themeBtn.querySelector("i");
  if (icon) icon.textContent = dark ? "light_mode" : "dark_mode";
  dom.themeBtn.setAttribute(
    "aria-label",
    dark ? "Switch to light theme" : "Switch to dark theme",
  );
}

function openSidebar() {
  dom.sidebar.classList.add("open");
  dom.scrim.classList.add("open");
}

function closeSidebar() {
  dom.sidebar.classList.remove("open");
  dom.scrim.classList.remove("open");
}

/* -- Routing -------------------------------------------------------------- */

function folderHash(id) {
  return id === "root" ? "#/" : `#/folder/${encodeURIComponent(id)}`;
}

function parseHash() {
  const hash = window.location.hash || "#/";
  if (hash.startsWith("#/folder/")) {
    return { view: "folder", id: decodeURIComponent(hash.slice(9)) };
  }
  if (hash.startsWith("#/search")) {
    const query = hash.indexOf("?");
    const params = new URLSearchParams(query >= 0 ? hash.slice(query + 1) : "");
    return { view: "search", q: params.get("q") || "" };
  }
  if (hash === "#/stats") return { view: "stats" };
  return { view: "folder", id: "root" };
}

async function navigateFolder(id) {
  const hash = folderHash(id);
  if (window.location.hash !== hash) {
    window.location.hash = hash;
    return;
  }
  await loadFolder(id);
}

function setLoading(loading, label) {
  dom.fileArea.setAttribute("aria-busy", loading ? "true" : "false");
  if (dom.loadingState) {
    dom.loadingState.classList.toggle("hidden", !loading);
    if (label && dom.loadingText) dom.loadingText.textContent = label;
  }
  if (loading) {
    dom.fileArea.classList.add("hidden");
    dom.emptyState.classList.add("hidden");
    hideMenus();
  }
}

async function loadFolder(id) {
  const token = ++folderToken;
  setLoading(true, "Loading folder…");
  try {
    const data = await api(`/api/nodes?parent_id=${encodeURIComponent(id)}`);
    if (token !== folderToken) return;
    state.folderId = data.parent.id;
    state.currentFolder = data.parent;
    state.path = data.path || [];
    state.items = data.items || [];
    state.search = "";
    state.searchResults = null;
    state.selected.clear();
    dom.searchInput.value = "";
    dom.clearSearch.classList.add("hidden");
    updateNav("drive");
    document.title =
      data.parent.id === "root" ? "DiscDrive" : `${data.parent.name} · DiscDrive`;
    render();
    closeSidebar();
    window.scrollTo(0, 0);
  } catch (error) {
    if (token !== folderToken) return;
    setLoading(false);
    dom.fileArea.classList.remove("hidden");
    showSnackbar(`Could not open folder: ${error.message}`);
    if (id !== "root") {
      history.replaceState(null, "", "#/");
      await loadFolder("root");
    }
  }
}

async function runSearch(query, updateHash = true) {
  const token = ++searchToken;
  state.search = query;
  state.selected.clear();
  if (!state.searchResults) setLoading(true, "Searching…");
  try {
    const data = await api(`/api/search?q=${encodeURIComponent(query)}&limit=100`);
    if (token !== searchToken) return;
    if (dom.searchInput.value.trim() !== query) return;
    state.searchResults = data.items || [];
    if (updateHash) {
      history.replaceState(null, "", `#/search?q=${encodeURIComponent(query)}`);
    }
    updateNav(null);
    document.title = `Search: ${query} · DiscDrive`;
    dom.clearSearch.classList.remove("hidden");
    render();
    closeSidebar();
  } catch (error) {
    if (token !== searchToken) return;
    setLoading(false);
    dom.fileArea.classList.remove("hidden");
    showSnackbar(`Search failed: ${error.message}`);
  }
}

async function route() {
  const parsed = parseHash();
  if (parsed.view === "stats") {
    if (!dom.statsDialog.open) await openStatsDialog();
    return;
  }
  if (dom.statsDialog.open) dom.statsDialog.close();
  if (parsed.view === "search") {
    dom.searchInput.value = parsed.q;
    if (parsed.q) {
      await runSearch(parsed.q, false);
    } else {
      await loadFolder("root");
    }
    return;
  }
  await loadFolder(parsed.id);
}

function updateNav(name) {
  for (const item of navItems) {
    const active = item.dataset.nav === name;
    item.classList.toggle("active", active);
    if (active) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
}

/* -- Rendering ------------------------------------------------------------ */

function render() {
  renderBreadcrumbs();
  renderFiles();
  renderSelectionBar();
}

function makeCrumb(label, options = {}) {
  const crumb = make("button", "crumb");
  crumb.type = "button";
  if (options.current) crumb.classList.add("current");
  if (options.dropId) crumb.dataset.dropId = options.dropId;
  if (options.icon) crumb.appendChild(iconEl(options.icon));
  crumb.appendChild(make("span", "", label));
  if (options.onClick) {
    crumb.addEventListener("click", options.onClick);
  }
  return crumb;
}

function addSeparator() {
  const separator = iconEl("chevron_right");
  separator.className = "crumb-sep";
  return separator;
}

function renderBreadcrumbs() {
  dom.breadcrumbs.replaceChildren();
  const searching = state.searchResults !== null;

  dom.breadcrumbs.appendChild(
    makeCrumb("My Drive", {
      icon: "hard_drive",
      current: !searching && state.path.length === 0,
      dropId: "root",
      onClick: () => navigateFolder("root"),
    }),
  );

  if (searching) {
    dom.breadcrumbs.appendChild(addSeparator());
    const current = makeCrumb(`Search: ${state.search}`, {
      icon: "search",
      current: true,
    });
    dom.breadcrumbs.appendChild(current);
    return;
  }

  state.path.forEach((node, index) => {
    dom.breadcrumbs.appendChild(addSeparator());
    dom.breadcrumbs.appendChild(
      makeCrumb(node.name, {
        current: index === state.path.length - 1,
        dropId: node.id,
        onClick: () => navigateFolder(node.id),
      }),
    );
  });
}

function createCard(item, searching) {
  const card = make("article", "file-card");
  card.dataset.id = item.id;
  card.dataset.kind = item.kind;
  card.draggable = true;
  card.setAttribute("role", "listitem");
  if (state.selected.has(item.id)) card.classList.add("selected");

  const checkWrap = make("label", "file-check");
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.checked = state.selected.has(item.id);
  checkbox.dataset.select = item.id;
  checkbox.setAttribute("aria-label", `Select ${item.name}`);
  checkWrap.appendChild(checkbox);
  card.appendChild(checkWrap);

  const open = make("button", "file-open");
  open.type = "button";
  open.dataset.open = item.id;
  open.setAttribute(
    "aria-label",
    `${item.kind === "folder" ? "Open folder" : "Preview file"}: ${item.name}`,
  );

  const type = itemType(item);
  const iconWrap = make("span", `file-icon type-${type}`);
  iconWrap.appendChild(iconEl(iconFor(item)));
  open.appendChild(iconWrap);

  const meta = make("span", "file-meta");
  meta.appendChild(make("span", "file-name", item.name));
  meta.appendChild(make("span", "file-sub", itemSubtitle(item, searching)));
  open.appendChild(meta);
  card.appendChild(open);

  const menu = make("button", "file-menu");
  menu.type = "button";
  menu.dataset.menu = item.id;
  menu.setAttribute("aria-label", `More actions for ${item.name}`);
  menu.appendChild(iconEl("more_vert"));
  card.appendChild(menu);

  return card;
}

function currentSource() {
  return state.searchResults !== null ? state.searchResults : state.items;
}

function renderFiles() {
  const searching = state.searchResults !== null;
  const sorted = sortItems(currentSource());
  dom.fileArea.replaceChildren();
  dom.fileArea.className = `file-area ${state.view}`;
  dom.fileArea.classList.remove("hidden");
  setLoading(false);

  if (sorted.length === 0) {
    dom.emptyState.classList.remove("hidden");
    dom.emptyTitle.textContent = searching ? "No results" : "This folder is empty";
    dom.emptyText.textContent = searching
      ? `Nothing matched “${state.search}”.`
      : "Upload files or create a folder to get started.";
    const actions = dom.emptyState.querySelector(".empty-actions");
    if (actions) actions.classList.toggle("hidden", searching);
  } else {
    dom.emptyState.classList.add("hidden");
    for (const item of sorted) {
      dom.fileArea.appendChild(createCard(item, searching));
    }
  }

  if (searching) {
    dom.searchSummary.classList.remove("hidden");
    dom.searchSummary.textContent = `${sorted.length} result${sorted.length === 1 ? "" : "s"} for “${state.search}”`;
  } else {
    dom.searchSummary.classList.add("hidden");
  }
  dom.dropOverlay.classList.add("hidden");
  dom.dropZone.classList.remove("dragover");
}

function renderSelectionBar() {
  const count = state.selected.size;
  dom.selectionBar.classList.toggle("hidden", count === 0);
  dom.selectionCount.textContent = `${count} selected`;
}

function toggleSelection(id, force) {
  const selected = typeof force === "boolean" ? force : !state.selected.has(id);
  if (selected) state.selected.add(id);
  else state.selected.delete(id);

  for (const card of dom.fileArea.querySelectorAll(".file-card")) {
    if (card.dataset.id !== id) continue;
    card.classList.toggle("selected", selected);
    const checkbox = card.querySelector('input[type="checkbox"]');
    if (checkbox) checkbox.checked = selected;
  }
  renderSelectionBar();
}

function clearSelection() {
  state.selected.clear();
  for (const card of dom.fileArea.querySelectorAll(".file-card")) {
    card.classList.remove("selected");
    const checkbox = card.querySelector('input[type="checkbox"]');
    if (checkbox) checkbox.checked = false;
  }
  renderSelectionBar();
}

function selectedItems() {
  const source = currentSource();
  return source.filter((item) => state.selected.has(item.id));
}

function findItem(id) {
  return currentSource().find((item) => item.id === id) || null;
}

function updateStatsUI(data) {
  state.stats = data;
  const quota = Number(data.quota_bytes) || 0;
  dom.storageBadge.textContent = quota ? `${data.percent || 0}%` : "Unlimited";
  dom.storageText.textContent = quota
    ? `${formatBytes(data.used_bytes)} of ${formatBytes(quota)} used`
    : `${formatBytes(data.used_bytes)} used · ${data.file_count} file${
        Number(data.file_count) === 1 ? "" : "s"
      }`;
  dom.storageBarWrap.classList.toggle("hidden", !quota);
  if (quota) dom.storageBar.value = Number(data.percent) || 0;
  if (state.config) dom.appVersion.textContent = `DiscDrive ${state.config.version}`;
  if (dom.statsDialog.open) renderStatsDialog(data);
}

function renderStatCard(label, value, options = {}) {
  const card = make("div", options.featured ? "stat-card featured" : "stat-card");
  card.appendChild(make("div", "stat-value", value));
  card.appendChild(make("div", "stat-label", label));
  return card;
}

function renderStatsDialog(data) {
  dom.statsContent.replaceChildren();

  // Primary figures: the two numbers that actually describe capacity usage.
  const primary = make("div", "stats-primary");
  primary.appendChild(
    renderStatCard("Used", formatBytes(data.used_bytes), { featured: true }),
  );
  primary.appendChild(
    renderStatCard(
      "Quota",
      data.quota_bytes ? formatBytes(data.quota_bytes) : "Unlimited",
      { featured: true },
    ),
  );
  dom.statsContent.appendChild(primary);

  // Secondary counters: supporting detail, compact tonal cards.
  const grid = make("div", "stats-grid");
  grid.appendChild(renderStatCard("Files", String(data.file_count)));
  grid.appendChild(renderStatCard("Folders", String(data.folder_count)));
  grid.appendChild(renderStatCard("Chunks", String(data.chunk_count)));
  grid.appendChild(renderStatCard("Webhooks", String(data.webhooks)));
  grid.appendChild(renderStatCard("Bot", data.bot ? "Connected" : "Not configured"));
  dom.statsContent.appendChild(grid);

  if (!data.bot) {
    const note = make("div", "banner warning");
    note.appendChild(iconEl("info"));
    const text = make("div");
    text.textContent =
      "No bot token is configured. Deletions remove the SQLite metadata but leave the Discord messages behind.";
    note.appendChild(text);
    dom.statsContent.appendChild(note);
  }

  const title = make("h3", "stats-section-title", "Discord channels");
  dom.statsContent.appendChild(title);

  if (!data.channels || data.channels.length === 0) {
    dom.statsContent.appendChild(make("p", "muted", "No chunks stored yet."));
    return;
  }

  const table = make("table", "channel-table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const label of ["Channel", "Chunks", "Size"]) {
    const th = document.createElement("th");
    th.textContent = label;
    headRow.appendChild(th);
  }
  head.appendChild(headRow);
  table.appendChild(head);

  const body = document.createElement("tbody");
  for (const channel of data.channels) {
    const row = document.createElement("tr");
    row.appendChild(make("td", "", channel.channel_id));
    row.appendChild(make("td", "", String(channel.chunks)));
    row.appendChild(make("td", "", formatBytes(channel.bytes)));
    body.appendChild(row);
  }
  table.appendChild(body);
  dom.statsContent.appendChild(table);
}

async function loadStats() {
  try {
    const data = await api("/api/stats");
    updateStatsUI(data);
  } catch (error) {
    dom.storageText.textContent = "Statistics unavailable";
  }
}

function showSetupError(message) {
  if (!dom.setupError) return;
  if (!message) {
    dom.setupError.textContent = "";
    dom.setupError.classList.add("hidden");
    return;
  }
  dom.setupError.textContent = message;
  dom.setupError.classList.remove("hidden");
}

function updateSetupBanners() {
  const cfg = state.config;
  if (!cfg) return;
  const needsSetup = Boolean(cfg.needs_setup || !cfg.configured);
  dom.setupBanner.classList.toggle("hidden", !needsSetup);
  if (dom.keyBackupBanner) {
    const showKeyBanner =
      Boolean(cfg.key_created) &&
      !needsSetup &&
      storeGet("discdrive-key-banner-dismissed", "") !== String(cfg.key_path || "");
    dom.keyBackupBanner.classList.toggle("hidden", !showKeyBanner);
    if (showKeyBanner && dom.keyBackupPath && cfg.key_path) {
      dom.keyBackupPath.textContent = cfg.key_path;
    }
  }
}

async function openSetupDialog() {
  if (!dom.setupDialog) return;
  showSetupError("");
  try {
    const info = await api("/api/setup");
    if (!info.needs_setup) return;
    if (dom.setupKeyPath && info.key_path) {
      dom.setupKeyPath.textContent = info.key_path;
    }
    if (dom.setupEnvPath && info.env_path) {
      dom.setupEnvPath.textContent = info.env_path;
    }
    if (dom.setupKeyMessage && info.key_path) {
      const lead = info.key_created
        ? "A new encryption key was just generated at "
        : "Your encryption key is stored at ";
      dom.setupKeyMessage.replaceChildren(
        document.createTextNode(lead),
        make("code", "", info.key_path),
        document.createTextNode(
          ". Losing this file makes all uploaded files permanently unrecoverable.",
        ),
      );
    }
  } catch (error) {
    showSetupError(`Could not load setup status: ${error.message}`);
  }
  if (!dom.setupDialog.open) {
    dom.setupDialog.showModal();
  }
}

async function loadConfig() {
  state.config = await api("/api/config");
  dom.appVersion.textContent = `DiscDrive ${state.config.version}`;
  updateSetupBanners();
}

async function openStatsDialog() {
  dom.statsContent.replaceChildren(make("p", "muted", "Loading statistics…"));
  if (!dom.statsDialog.open) dom.statsDialog.showModal();
  updateNav("stats");
  try {
    const data = await api("/api/stats");
    updateStatsUI(data);
    renderStatsDialog(data);
  } catch (error) {
    dom.statsContent.replaceChildren(
      make("p", "muted", `Could not load statistics: ${error.message}`),
    );
  }
}

/* -- Uploads -------------------------------------------------------------- */

function scheduleUploadsRender() {
  if (uploadRenderQueued) return;
  uploadRenderQueued = true;
  requestAnimationFrame(() => {
    uploadRenderQueued = false;
    renderUploads();
  });
}

const UPLOAD_STEPS = [
  { key: "send", label: "Sending to server" },
  { key: "process", label: "Split & encrypt" },
  { key: "discord", label: "Uploading to Discord" },
];

function uploadStepIndex(entry) {
  if (entry.status === "done") return 2;
  if (entry.status === "skipped") return 0;
  if (!entry.sentToServer) return 0;
  if (
    entry.serverStage === "discord" ||
    entry.serverStage === "done" ||
    entry.discordStarted
  ) {
    return 2;
  }
  return 1;
}

function uploadChunkTotal(entry, fallback = 0) {
  if (entry.serverChunksTotal) return entry.serverChunksTotal;
  const chunkBytes = state.config && state.config.chunk_bytes;
  if (chunkBytes && entry.size) return Math.ceil(entry.size / chunkBytes);
  if (fallback) return fallback;
  return entry.processingChunks || 0;
}

function uploadStatusText(entry) {
  if (entry.status === "queued") return "Queued";
  if (entry.status === "uploading") return "Uploading";
  if (entry.status === "done") return "Done";
  if (entry.status === "skipped") return "Skipped";
  return "Failed";
}

function uploadProgress(entry) {
  const index = uploadStepIndex(entry);
  const step = UPLOAD_STEPS[index];
  const done = entry.status === "done";
  const failed = entry.status === "error" || entry.status === "skipped";
  const view = {
    key: step.key,
    step: index + 1,
    total: UPLOAD_STEPS.length,
    label: done ? "Upload complete" : step.label,
    detail: "",
    value: null,
    state: "active",
  };

  if (step.key === "send") {
    const sendTotal = entry.uploadTotal || entry.size;
    let value = 0;
    let indeterminate = false;
    if (entry.status === "uploading") {
      if (sendTotal && entry.loaded > 0) {
        value = Math.min(100, (entry.loaded / sendTotal) * 100);
      } else if (!sendTotal) {
        indeterminate = true;
      }
    }
    let detail = `${Math.round(value)}%`;
    if (entry.status === "queued") detail = "Waiting…";
    else if (failed && entry.error) detail = entry.error;
    else if (indeterminate) detail = "Sending…";
    return {
      ...view,
      detail,
      value: indeterminate ? null : value,
      state: failed
        ? "error"
        : entry.status === "queued"
          ? "pending"
          : "active",
    };
  }

  if (step.key === "process") {
    const chunkTotal = uploadChunkTotal(entry, entry.processingChunks || 0);
    const prepared = Math.min(entry.processingChunks || 0, chunkTotal);
    let value = null;
    if (entry.processingPercent != null) {
      value = Math.max(0, Math.min(100, entry.processingPercent));
    }
    const parts = [
      value != null ? `${Math.round(value)}%` : "Preparing…",
    ];
    if (chunkTotal > 0) parts.push(`chunk ${prepared}/${chunkTotal}`);
    else if (entry.processingChunks) {
      parts.push(
        `${entry.processingChunks} chunk${entry.processingChunks === 1 ? "" : "s"}`,
      );
    }
    if (entry.processingBytes != null && entry.size) {
      parts.push(`${formatBytes(entry.processingBytes)} / ${formatBytes(entry.size)}`);
    }
    return {
      ...view,
      detail: parts.join(" · "),
      value,
      state: failed ? "error" : "active",
    };
  }

  let value = null;
  if (done) value = 100;
  else if (entry.serverPercent != null) {
    value = Math.max(0, Math.min(100, entry.serverPercent));
  }
  let detail;
  if (done) {
    detail = "100%";
  } else if (entry.serverPercent != null) {
    const parts = [`${Math.round(entry.serverPercent)}%`];
    if (entry.serverBytes != null && entry.size) {
      parts.push(`${formatBytes(entry.serverBytes)} / ${formatBytes(entry.size)}`);
    }
    if (entry.serverChunksTotal > 0) {
      parts.push(`chunk ${entry.serverChunksDone}/${entry.serverChunksTotal}`);
    }
    if (entry.serverRate > 0 && entry.serverEta != null) {
      parts.push(
        `${formatBytes(entry.serverRate)}/s · ETA ${formatDuration(entry.serverEta)}`,
      );
    }
    detail = parts.join(" · ");
  } else {
    detail = "Waiting for Discord…";
  }
  return {
    ...view,
    detail,
    value,
    state: done ? "done" : failed ? "error" : "active",
  };
}

function updateFabState() {
  const panelVisible = !dom.uploadPanel.classList.contains("hidden");
  document.body.classList.toggle("uploads-open", panelVisible);
}

function renderUploads() {
  const entries = Array.from(state.uploads.values());
  if (entries.length === 0) {
    dom.uploadPanel.classList.add("hidden");
    updateFabState();
    return;
  }
  dom.uploadPanel.classList.remove("hidden");
  updateFabState();
  dom.uploadList.replaceChildren();

  let active = 0;
  let queued = 0;
  let failed = 0;

  for (const entry of entries) {
    if (entry.status === "queued") queued += 1;
    if (entry.status === "uploading") active += 1;
    if (entry.status === "error") failed += 1;

    const item = make("div", `upload-item${entry.status === "error" ? " error" : ""}`);
    const row = make("div", "upload-row");
    row.appendChild(make("span", "upload-name", entry.name));
    row.appendChild(make("span", "upload-status", uploadStatusText(entry)));
    item.appendChild(row);

    const view = uploadProgress(entry);
    const block = make("div", "upload-phase");
    block.dataset.phase = view.key;
    block.dataset.state = view.state;
    const head = make("div", "upload-phase-head");
    const label = make("span", "upload-phase-label");
    label.appendChild(
      make("span", "upload-phase-step", `${view.step}/${view.total}`),
    );
    label.appendChild(make("span", "upload-phase-name", view.label));
    head.appendChild(label);
    head.appendChild(make("span", "upload-phase-detail", view.detail));
    block.appendChild(head);
    const progress = document.createElement("progress");
    progress.max = 100;
    if (view.value == null) progress.removeAttribute("value");
    else progress.value = Math.max(0, Math.min(100, view.value));
    progress.setAttribute(
      "aria-label",
      `${view.label}, step ${view.step} of ${view.total}`,
    );
    block.appendChild(progress);
    item.appendChild(block);
    dom.uploadList.appendChild(item);
  }

  const pending = active + queued;
  dom.uploadTitle.textContent = pending
    ? `Uploading ${pending} file${pending === 1 ? "" : "s"}`
    : failed
      ? `${failed} upload${failed === 1 ? "" : "s"} failed`
      : "Uploads complete";
  dom.uploadClear.classList.toggle("hidden", pending > 0);
}

function parseXhrError(xhr) {
  try {
    const data = JSON.parse(xhr.responseText);
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((entry) => entry.msg || JSON.stringify(entry)).join("; ");
    }
    if (data.detail) return JSON.stringify(data.detail);
  } catch (error) {
    /* not JSON */
  }
  return xhr.statusText || `HTTP ${xhr.status}`;
}

let refreshTimer = null;

function scheduleRefresh() {
  window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(refreshFolderQuietly, 250);
}

async function refreshFolderQuietly() {
  const folder = state.folderId;
  try {
    const data = await api(`/api/nodes?parent_id=${encodeURIComponent(folder)}`);
    if (state.folderId !== folder || state.searchResults !== null) return;
    state.currentFolder = data.parent;
    state.path = data.path || [];
    state.items = data.items || [];
    render();
  } catch (error) {
    /* the folder may have been deleted while uploading */
  }
}

function pumpUploads() {
  if (state.activeUploads >= 2) return;
  for (const entry of state.uploads.values()) {
    if (state.activeUploads >= 2) break;
    if (entry.status !== "queued") continue;
    startUpload(entry);
  }
}

/* Server-side uploads keep running after the tab is closed or reloaded.
   Polling the server registry lets a reloaded page pick the bars back up
   and refresh the folder listing once Discord finishes. */

let uploadsPoll = null;

function ensureUploadsPolling() {
  if (uploadsPoll !== null) return;
  uploadsPoll = window.setInterval(pollUploads, 700);
}

function stopUploadsPolling() {
  if (uploadsPoll === null) return;
  window.clearInterval(uploadsPoll);
  uploadsPoll = null;
}

function applyServerProgress(entry, info) {
  const previousStage = entry.serverStage || "";
  entry.serverStage = info.stage || previousStage;
  if (entry.serverStage === "discord" && previousStage !== "discord") {
    entry.serverSamples = [];
    entry.serverRate = 0;
    entry.serverEta = null;
  }
  if (entry.serverStage === "discord" || entry.serverStage === "done") {
    entry.discordStarted = true;
  }
  entry.processingPercent =
    info.processing_percent != null ? Number(info.processing_percent) : null;
  entry.processingBytes =
    info.processing_bytes != null ? Number(info.processing_bytes) : null;
  entry.processingChunks = Number(info.chunks_prepared) || 0;
  entry.serverPercent = info.percent;
  entry.serverBytes = info.discord_bytes;
  entry.serverChunksDone = info.chunks_done || 0;
  entry.serverChunksTotal = info.chunks_total || 0;
  if (info.total_bytes) entry.size = info.total_bytes;

  const total = info.total_bytes || entry.size || 0;
  const bytes = Number(info.discord_bytes) || 0;
  const now = Date.now();
  let samples = Array.isArray(entry.serverSamples) ? entry.serverSamples : [];
  if (samples.length && bytes < samples[samples.length - 1].bytes) samples = [];
  samples.push({ t: now, bytes });
  if (samples.length > 60) samples.splice(0, samples.length - 60);
  entry.serverSamples = samples;

  let rate = 0;
  const first = samples[0];
  const dt = (now - first.t) / 1000;
  if (dt >= 0.4 && bytes > first.bytes) {
    rate = (bytes - first.bytes) / dt;
  } else {
    // Fall back to the server timestamp for the first sample (e.g. a
    // resumed upload seen mid-flight), ignoring wildly skewed clocks.
    const started = info.started_at ? Date.parse(info.started_at) : NaN;
    const elapsed = Number.isFinite(started) ? (now - started) / 1000 : 0;
    if (elapsed > 0.5 && elapsed < 86400 && bytes > 0) {
      rate = bytes / elapsed;
    }
  }
  if (rate > 0) {
    entry.serverRate = rate;
    entry.serverEta = total > bytes ? (total - bytes) / rate : 0;
  } else {
    entry.serverRate = entry.serverRate || 0;
    entry.serverEta = null;
  }
}

async function pollUploads() {
  let data;
  try {
    data = await api("/api/uploads");
  } catch (error) {
    return;
  }
  const server = new Map(
    (data.uploads || []).map((info) => [info.upload_id, info]),
  );
  let refresh = false;

  for (const entry of Array.from(state.uploads.values())) {
    if (entry.external) {
      const info = server.get(entry.uploadId);
      if (!info) {
        // The server finished long ago (registry pruned) or never saw it.
        entry.missingPolls = (entry.missingPolls || 0) + 1;
        if (entry.missingPolls >= 3) state.uploads.delete(entry.id);
        continue;
      }
      applyServerProgress(entry, info);
      if (info.status !== "uploading") {
        state.uploads.delete(entry.id);
        refresh = true;
        if (info.status === "done") {
          showSnackbar(`“${entry.name}” finished uploading.`);
        } else {
          showSnackbar(`Upload failed: ${entry.name}`, {
            action: "Details",
            onAction: () =>
              showSnackbar(info.error || "Upload failed", { duration: 8000 }),
          });
        }
      }
      continue;
    }
    const info = server.get(entry.uploadId);
    if (info) applyServerProgress(entry, info);
  }

  scheduleUploadsRender();
  if (refresh) {
    scheduleRefresh();
    loadStats();
  }
  const stillUploading = Array.from(state.uploads.values()).some(
    (entry) => entry.status === "uploading" || entry.status === "queued",
  );
  if (!stillUploading) stopUploadsPolling();
}

async function resumeServerUploads() {
  let data;
  try {
    data = await api("/api/uploads");
  } catch (error) {
    return;
  }
  const active = (data.uploads || []).filter(
    (info) => info.status === "uploading",
  );
  // If something finished moments ago (while this page was still loading),
  // refresh the listing once so the new file shows up immediately.
  const finishedRecently = (data.uploads || []).some((info) => {
    if (info.status === "uploading" || !info.finished_at) return false;
    const when = Date.parse(info.finished_at);
    return Number.isFinite(when) && Date.now() - when < 30000;
  });
  if (finishedRecently) {
    scheduleRefresh();
    loadStats();
  }
  if (active.length === 0) return;

  dom.uploadPanel.classList.remove("hidden");
  dom.uploadPanel.classList.remove("collapsed");
  dom.uploadToggle.querySelector("i").textContent = "expand_more";

  for (const info of active) {
    const id = `s${info.upload_id}`;
    if (state.uploads.has(id)) continue;
    const entry = {
      id,
      uploadId: info.upload_id,
      file: null,
      name: info.name || "Upload",
      size: info.total_bytes || 0,
      loaded: 0,
      status: "uploading",
      error: "",
      overwrite: false,
      parentId: info.parent_id || state.folderId,
      xhr: null,
      finished: true,
      sentToServer: true,
      external: true,
      serverStage: "",
      discordStarted: false,
      processingPercent: null,
      processingBytes: null,
      processingChunks: 0,
      serverRate: 0,
      serverEta: null,
      serverSamples: [],
    };
    applyServerProgress(entry, info);
    state.uploads.set(id, entry);
  }
  scheduleUploadsRender();
  ensureUploadsPolling();
}

function startUpload(entry) {
  entry.status = "uploading";
  entry.loaded = 0;
  entry.error = "";
  entry.finished = false;
  entry.sentToServer = false;
  entry.external = false;
  entry.serverStage = "";
  entry.discordStarted = false;
  entry.processingPercent = null;
  entry.processingBytes = null;
  entry.processingChunks = 0;
  entry.serverPercent = null;
  entry.serverBytes = null;
  entry.serverChunksDone = 0;
  entry.serverChunksTotal = 0;
  entry.serverRate = 0;
  entry.serverEta = null;
  entry.serverSamples = [];
  entry.uploadTotal = 0;
  if (!entry.uploadId) {
    entry.uploadId =
      window.crypto && crypto.randomUUID
        ? crypto.randomUUID()
        : `up-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
  state.activeUploads += 1;
  scheduleUploadsRender();
  ensureUploadsPolling();

  const xhr = new XMLHttpRequest();
  entry.xhr = xhr;
  const params = new URLSearchParams({
    parent_id: entry.parentId,
    name: entry.name,
    overwrite: entry.overwrite ? "true" : "false",
    upload_id: entry.uploadId,
  });
  xhr.open("POST", `/api/upload/raw?${params.toString()}`);
  xhr.setRequestHeader("Content-Type", "application/octet-stream");

  xhr.upload.addEventListener("progress", (event) => {
    if (!event.lengthComputable) return;
    entry.loaded = event.loaded;
    entry.uploadTotal = event.total || entry.size;
    scheduleUploadsRender();
  });

  // Fired once the whole body reached the server: from here on the upload
  // survives closing the tab, so the beforeunload warning goes away.
  xhr.upload.addEventListener("load", () => {
    entry.sentToServer = true;
    scheduleUploadsRender();
  });

  function finish() {
    if (entry.finished) return;
    entry.finished = true;
    state.activeUploads = Math.max(0, state.activeUploads - 1);
    entry.xhr = null;
  }

  xhr.addEventListener("load", () => {
    finish();
    entry.sentToServer = true;
    if (xhr.status >= 200 && xhr.status < 300) {
      entry.status = "done";
      entry.loaded = entry.size;
      entry.serverStage = "done";
      entry.discordStarted = true;
      entry.processingPercent = 100;
      entry.processingBytes = entry.size;
      entry.serverPercent = 100;
      entry.serverBytes = entry.size;
      scheduleUploadsRender();
      scheduleRefresh();
      loadStats();
      pumpUploads();
      return;
    }

    if (xhr.status === 409 && !entry.overwrite) {
      let replace = false;
      try {
        replace = window.confirm(`“${entry.name}” already exists. Replace it?`);
      } catch (error) {
        replace = false;
      }
      if (replace) {
        entry.overwrite = true;
        entry.status = "queued";
        entry.loaded = 0;
        scheduleUploadsRender();
        pumpUploads();
        return;
      }
      entry.status = "skipped";
      entry.error = "Already exists";
      scheduleUploadsRender();
      pumpUploads();
      return;
    }

    entry.status = "error";
    entry.error = parseXhrError(xhr);
    scheduleUploadsRender();
    showSnackbar(`Upload failed: ${entry.name}`, {
      action: "Details",
      onAction: () => showSnackbar(entry.error, { duration: 8000 }),
    });
    pumpUploads();
  });

  xhr.addEventListener("error", () => {
    finish();
    entry.status = "error";
    entry.error = "Network error";
    scheduleUploadsRender();
    pumpUploads();
  });

  xhr.addEventListener("abort", () => {
    finish();
    entry.status = "error";
    entry.error = "Cancelled";
    scheduleUploadsRender();
    pumpUploads();
  });

  xhr.send(entry.file);
}

function enqueueFiles(fileList) {
  const files = Array.from(fileList || []).filter((file) => file && file.name);
  if (files.length === 0) return;
  if (state.config && !state.config.configured) {
    showSnackbar("Configure DISCORD_WEBHOOKS in .env before uploading.");
    return;
  }
  if (state.searchResults !== null) {
    showSnackbar("Open a folder before uploading files.");
    return;
  }

  dom.uploadPanel.classList.remove("hidden");
  dom.uploadPanel.classList.remove("collapsed");
  dom.uploadToggle.querySelector("i").textContent = "expand_more";

  for (const file of files) {
    const id = `u${(state.uploadSeq += 1)}`;
    state.uploads.set(id, {
      id,
      file,
      name: file.name,
      size: file.size,
      loaded: 0,
      status: file.size === 0 ? "error" : "queued",
      error: file.size === 0 ? "Empty file" : "",
      overwrite: false,
      parentId: state.folderId,
      xhr: null,
      finished: false,
      sentToServer: false,
      external: false,
    });
  }
  scheduleUploadsRender();
  pumpUploads();
}

function clearFinishedUploads() {
  for (const [id, entry] of state.uploads.entries()) {
    if (entry.status === "uploading" || entry.status === "queued") continue;
    state.uploads.delete(id);
  }
  renderUploads();
}

function triggerDownload(url) {
  const link = document.createElement("a");
  link.href = url;
  link.download = "";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function downloadItem(item) {
  if (!item) return;
  if (item.kind === "file") {
    triggerDownload(`/api/files/${encodeURIComponent(item.id)}/download`);
    return;
  }
  showSnackbar("Preparing ZIP archive…", { duration: 6000 });
  triggerDownload(`/api/archive?ids=${encodeURIComponent(item.id)}`);
}

function downloadItems(items) {
  if (items.length === 0) return;
  if (items.length === 1) {
    downloadItem(items[0]);
    return;
  }
  showSnackbar(`Preparing ZIP with ${items.length} items…`, { duration: 6000 });
  triggerDownload(`/api/archive?ids=${items.map((item) => encodeURIComponent(item.id)).join(",")}`);
}

/* -- Drag and drop -------------------------------------------------------- */

function hasFiles(event) {
  const transfer = event.dataTransfer;
  return Boolean(transfer && Array.from(transfer.types || []).includes("Files"));
}

function hasNodes(event) {
  const transfer = event.dataTransfer;
  return Boolean(transfer && Array.from(transfer.types || []).includes(NODE_MIME));
}

function clearDropTargets() {
  for (const card of dom.fileArea.querySelectorAll(".drop-target")) {
    card.classList.remove("drop-target");
  }
}

function showDropOverlay() {
  dom.dropOverlay.classList.remove("hidden");
  dom.dropZone.classList.add("dragover");
}

function hideDropOverlay() {
  dom.dropOverlay.classList.add("hidden");
  dom.dropZone.classList.remove("dragover");
}

/* -- Menus and item actions ----------------------------------------------- */

function hideMenus() {
  dom.contextMenu.classList.add("hidden");
  dom.sortMenu.classList.add("hidden");
  dom.sortBtn.setAttribute("aria-expanded", "false");
}

function positionMenu(menu, x, y) {
  menu.classList.remove("hidden");
  const rect = menu.getBoundingClientRect();
  const left = Math.max(8, Math.min(x, window.innerWidth - rect.width - 8));
  const top = Math.max(8, Math.min(y, window.innerHeight - rect.height - 8));
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
}

function openContextMenu(item, x, y) {
  if (!item) return;
  state.contextNode = item;
  if (!state.selected.has(item.id)) {
    clearSelection();
    toggleSelection(item.id, true);
  }
  positionMenu(dom.contextMenu, x, y);
}

function openItem(item) {
  if (!item) return;
  if (item.kind === "folder") navigateFolder(item.id);
  else openPreview(item);
}

async function refreshCurrent() {
  if (state.searchResults !== null && state.search) {
    await runSearch(state.search, false);
  } else {
    await loadFolder(state.folderId);
  }
}

async function moveNodes(ids, targetId) {
  if (!ids.length) return;
  const results = await Promise.allSettled(
    ids.map((id) =>
      api(`/api/nodes/${encodeURIComponent(id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ parent_id: targetId }),
      }),
    ),
  );
  const failed = results.filter((result) => result.status === "rejected");
  clearSelection();
  await refreshCurrent();
  loadStats();
  if (failed.length) {
    showSnackbar(`Could not move ${failed.length} item(s): ${failed[0].reason.message}`);
  } else {
    showSnackbar(`${ids.length} item${ids.length === 1 ? "" : "s"} moved`);
  }
}

/* -- Dialogs -------------------------------------------------------------- */

function openFolderDialog() {
  dom.folderName.value = "";
  dom.folderDialog.showModal();
  window.setTimeout(() => dom.folderName.focus(), 30);
}

function openRename(item) {
  state.renameTarget = item;
  dom.renameName.value = item.name;
  dom.renameDialog.showModal();
  window.setTimeout(() => {
    dom.renameName.focus();
    const dot = item.name.lastIndexOf(".");
    if (dot > 0) dom.renameName.setSelectionRange(0, dot);
    else dom.renameName.select();
  }, 30);
}

function openMove(items) {
  if (!items.length) return;
  state.moveTargets = items;
  state.moveFolderId = "root";
  state.movePath = [];
  dom.moveDialog.showModal();
  renderMoveDialog();
}

function moveCrumb(label, onClick, current = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (current) button.disabled = true;
  button.addEventListener("click", onClick);
  return button;
}

async function renderMoveDialog() {
  dom.moveBreadcrumbs.replaceChildren();
  dom.moveBreadcrumbs.appendChild(
    moveCrumb("My Drive", () => {
      state.moveFolderId = "root";
      state.movePath = [];
      renderMoveDialog();
    }, state.moveFolderId === "root"),
  );

  state.movePath.forEach((node, index) => {
    const separator = iconEl("chevron_right");
    separator.className = "crumb-sep";
    dom.moveBreadcrumbs.appendChild(separator);
    dom.moveBreadcrumbs.appendChild(
      moveCrumb(node.name, () => {
        state.movePath = state.movePath.slice(0, index + 1);
        state.moveFolderId = node.id;
        renderMoveDialog();
      }, index === state.movePath.length - 1),
    );
  });

  dom.moveList.replaceChildren(make("p", "muted", "Loading…"));
  try {
    const data = await api(`/api/nodes?parent_id=${encodeURIComponent(state.moveFolderId)}`);
    dom.moveList.replaceChildren();
    const targetIds = new Set(state.moveTargets.map((item) => item.id));
    const folders = (data.items || []).filter(
      (item) => item.kind === "folder" && !targetIds.has(item.id),
    );
    if (folders.length === 0) {
      dom.moveList.appendChild(make("p", "muted", "No subfolders here."));
      return;
    }
    for (const folder of folders) {
      const button = make("button", "move-item");
      button.type = "button";
      button.appendChild(iconEl("folder"));
      button.appendChild(make("span", "", folder.name));
      button.addEventListener("click", () => {
        state.movePath = state.movePath.concat([{ id: folder.id, name: folder.name }]);
        state.moveFolderId = folder.id;
        renderMoveDialog();
      });
      dom.moveList.appendChild(button);
    }
  } catch (error) {
    dom.moveList.replaceChildren(
      make("p", "muted", `Could not load folders: ${error.message}`),
    );
  }
}

function openDelete(items) {
  if (!items.length) return;
  state.deleteTargets = items;
  let text;
  if (items.length === 1) {
    const item = items[0];
    text =
      item.kind === "folder"
        ? `“${item.name}” and everything inside it will be permanently deleted.`
        : `“${item.name}” will be permanently deleted.`;
  } else {
    text = `${items.length} items and all their contents will be permanently deleted.`;
  }
  if (state.config && !state.config.bot) {
    text +=
      " No bot token is configured, so the Discord messages will be left behind.";
  }
  dom.deleteText.textContent = text;
  dom.deleteConfirm.disabled = false;
  dom.deleteDialog.showModal();
}

/* -- Preview -------------------------------------------------------------- */

const TEXT_EXTENSIONS = new Set([
  "txt", "md", "markdown", "log", "csv", "tsv", "json", "xml", "yaml", "yml",
  "toml", "ini", "conf", "js", "mjs", "ts", "tsx", "jsx", "css", "html", "htm",
  "py", "sh", "bash", "zsh", "go", "rs", "java", "c", "h", "cpp", "sql", "env",
  "srt", "vtt", "ass", "ssa", "sub",
]);

const JXL_PROBE =
  "data:image/jxl;base64,/woIkAEBYAALVPISxmZ7YZCQcMQYFx7fnODIskFFJQk=";

let jxlSupportPromise = null;

function canPreviewText(item) {
  const mime = (item.mime || "").toLowerCase();
  if (mime.startsWith("text/")) return true;
  if (
    ["application/json", "application/xml", "application/javascript", "application/x-yaml", "application/toml", "application/x-sh"].includes(mime)
  ) {
    return true;
  }
  return TEXT_EXTENSIONS.has(fileExtension(item.name));
}

function isJxlItem(item) {
  const mime = (item.mime || "").toLowerCase();
  return (
    mime === "image/jxl" ||
    mime === "image/jpeg-xl" ||
    fileExtension(item.name) === "jxl"
  );
}

function browserSupportsJxl() {
  if (!jxlSupportPromise) {
    jxlSupportPromise = new Promise((resolve) => {
      const probe = new Image();
      let settled = false;
      let timer = 0;
      const finish = (supported) => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        probe.onload = null;
        probe.onerror = null;
        resolve(supported);
      };
      probe.onload = () => finish(probe.naturalWidth > 0);
      probe.onerror = () => finish(false);
      probe.src = JXL_PROBE;
      timer = window.setTimeout(() => finish(false), 2000);
    });
  }
  return jxlSupportPromise;
}

function setPreviewLoading(message) {
  const wrap = make("div", "preview-loading");
  wrap.setAttribute("role", "status");
  wrap.appendChild(document.createElement("progress"));
  wrap.appendChild(make("span", "", message));
  dom.previewBody.replaceChildren(wrap);
}

function showPreviewError(message) {
  const fallback = make("div", "preview-fallback");
  fallback.appendChild(iconEl("error"));
  fallback.appendChild(make("p", "", message));
  dom.previewBody.replaceChildren(fallback);
}

function loadImagePreview(item, source, token) {
  if (!isJxlItem(item)) {
    const image = document.createElement("img");
    image.src = source;
    image.alt = item.name;
    image.width = 1600;
    image.height = 1000;
    dom.previewBody.replaceChildren(image);
    return;
  }

  setPreviewLoading("Checking JPEG XL support…");
  browserSupportsJxl().then((supported) => {
    if (token !== previewToken) return;
    const image = document.createElement("img");
    image.alt = item.name;
    image.decoding = "async";
    image.width = 1600;
    image.height = 1000;
    image.addEventListener(
      "error",
      () => {
        if (token !== previewToken) return;
        showPreviewError("Could not load this image preview.");
      },
      { once: true },
    );
    const wrap = make("div", "image-preview");
    wrap.appendChild(image);
    if (supported) {
      image.src = source;
    } else {
      image.src = `${source}?format=jpg`;
      wrap.appendChild(
        make(
          "p",
          "preview-caption",
          "Preview converted from JPEG XL to JPG because this browser cannot display JXL.",
        ),
      );
    }
    dom.previewBody.replaceChildren(wrap);
  });
}

async function loadTextPreview(item, token) {
  const pre = make("pre", "", "Loading preview…");
  dom.previewBody.replaceChildren(pre);
  try {
    const response = await fetch(
      `/api/files/${encodeURIComponent(item.id)}/preview`,
      { headers: { Range: "bytes=0-1048575" } },
    );
    if (!response.ok) throw new Error(await readError(response));
    const text = await response.text();
    if (token !== previewToken) return;
    const contentRange = response.headers.get("Content-Range") || "";
    const match = contentRange.match(/\/(\d+)$/);
    const total = match ? Number(match[1]) : text.length;
    pre.textContent =
      text + (total > 1048576 ? "\n\nPreview truncated at 1 MB." : "");
  } catch (error) {
    if (token !== previewToken) return;
    pre.textContent = `Could not load preview: ${error.message}`;
  }
}

let videoJsPromise = null;

function videoJsReady() {
  const tags = ["video-player", "video-skin", "hlsjs-video"];
  if (tags.every((tag) => customElements.get(tag))) {
    return Promise.resolve(true);
  }
  if (!videoJsPromise) {
    videoJsPromise = Promise.race([
      Promise.all(tags.map((tag) => customElements.whenDefined(tag))).then(() => true),
      new Promise((resolve) => window.setTimeout(() => resolve(false), 6000)),
    ]).then((ready) => {
      if (!ready) videoJsPromise = null;
      return ready;
    });
  }
  return videoJsPromise;
}

function renderNativeVideo(item, token) {
  if (token !== previewToken) return;
  const video = document.createElement("video");
  video.src = `/api/files/${encodeURIComponent(item.id)}/preview`;
  video.controls = true;
  video.preload = "metadata";
  video.playsInline = true;
  video.addEventListener(
    "error",
    () => {
      if (token !== previewToken) return;
      const fallback = make("div", "preview-fallback");
      fallback.appendChild(iconEl("error"));
      fallback.appendChild(
        make("p", "", "This video could not be played in the browser. Download it to watch it."),
      );
      const link = make("a", "btn btn--filled", "Download");
      link.href = `/api/files/${encodeURIComponent(item.id)}/download`;
      fallback.appendChild(link);
      dom.previewBody.replaceChildren(fallback);
    },
    { once: true },
  );
  dom.previewBody.replaceChildren(video);
}

async function loadVideoPreview(item, token) {
  setPreviewLoading("Preparing video (downloading the file and encoding with FFmpeg)…");
  let infoPromise;
  try {
    infoPromise = api(`/api/files/${encodeURIComponent(item.id)}/media`);
  } catch (error) {
    renderNativeVideo(item, token);
    return;
  }
  let info = null;
  let infoSettled = false;
  infoPromise.then(
    (value) => {
      info = value;
      infoSettled = true;
    },
    () => {
      infoSettled = true;
    },
  );
  while (!infoSettled) {
    if (token !== previewToken) return;
    let progress = null;
    try {
      progress = await api(`/api/files/${encodeURIComponent(item.id)}/media/progress`);
    } catch (error) {
      progress = null;
    }
    if (progress && progress.state === "downloading" && progress.total > 0) {
      const percent = Math.round((progress.done / progress.total) * 100);
      setPreviewLoading(
        `Preparing video (downloading the file): ${percent}% (${progress.done}/${progress.total} chunks)`,
      );
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
  if (token !== previewToken) return;
  if (!info || info.mode !== "hls" || !info.master_url) {
    renderNativeVideo(item, token);
    return;
  }
  if (!(await videoJsReady())) {
    if (token === previewToken) renderNativeVideo(item, token);
    return;
  }
  if (token !== previewToken) return;

  const wrapper = make("div", "video-preview");
  if (info.width && info.height) {
    wrapper.style.setProperty("--video-aspect", String(info.width / info.height));
    wrapper.style.setProperty("--video-aspect-ratio", `${info.width} / ${info.height}`);
  }
  const player = document.createElement("video-player");
  const skin = document.createElement("video-skin");
  skin.className = "dd-video-skin";
  const media = document.createElement("hlsjs-video");
  media.setAttribute("playsinline", "");
  media.setAttribute("preload", "metadata");
  media.setAttribute("src", info.master_url);
  media.source = {
    src: info.master_url,
    type: "application/vnd.apple.mpegurl",
    preferPlayback: "mse",
  };
  for (const subtitle of info.subtitles || []) {
    if (!subtitle.url) continue;
    const track = document.createElement("track");
    track.kind = "subtitles";
    track.src = subtitle.url;
    track.srclang = subtitle.language || "und";
    track.label = subtitle.label || "Subtitles";
    media.appendChild(track);
  }
  let fellBack = false;
  media.addEventListener("error", () => {
    if (token !== previewToken || fellBack) return;
    fellBack = true;
    try {
      media.pause();
    } catch (error) {
      /* element already torn down */
    }
    renderNativeVideo(item, token);
  });
  skin.appendChild(media);
  player.appendChild(skin);
  wrapper.appendChild(player);
  dom.previewBody.replaceChildren(wrapper);
}

function stopPreviewMedia() {
  const elements = dom.previewBody.querySelectorAll("hlsjs-video, video, audio");
  for (const media of elements) {
    try {
      media.pause();
    } catch (error) {
      /* ignore */
    }
    if (media.localName === "hlsjs-video") {
      try {
        media.removeAttribute("src");
      } catch (error) {
        /* ignore */
      }
      try {
        if (media.engine && typeof media.engine.destroy === "function") {
          media.engine.destroy();
        }
      } catch (error) {
        /* ignore */
      }
      continue;
    }
    media.removeAttribute("src");
    for (const source of media.querySelectorAll("source")) source.remove();
    if (typeof media.load === "function") media.load();
  }
}

function openPreview(item) {
  state.contextNode = item;
  const token = ++previewToken;
  stopPreviewMedia();
  dom.previewName.textContent = item.name;
  dom.previewMeta.textContent = `${formatBytes(item.size)} · ${formatDateTime(item.updated_at)}`;
  dom.previewIcon.textContent = iconFor(item);
  dom.previewDownload.href = `/api/files/${encodeURIComponent(item.id)}/download`;
  dom.previewBody.replaceChildren();

  const source = `/api/files/${encodeURIComponent(item.id)}/preview`;
  const type = itemType(item);

  if (type === "image") {
    loadImagePreview(item, source, token);
  } else if (type === "video") {
    loadVideoPreview(item, token);
  } else if (type === "audio") {
    const audio = document.createElement("audio");
    audio.src = source;
    audio.controls = true;
    audio.preload = "metadata";
    dom.previewBody.appendChild(audio);
  } else if (type === "pdf") {
    const frame = document.createElement("iframe");
    frame.src = source;
    frame.title = item.name;
    dom.previewBody.appendChild(frame);
  } else if (canPreviewText(item)) {
    loadTextPreview(item, token);
  } else {
    const fallback = make("div", "preview-fallback");
    fallback.appendChild(iconEl(iconFor(item)));
    fallback.appendChild(make("p", "", "No in-browser preview for this file type."));
    const link = make("a", "btn btn--filled", "Download");
    link.href = `/api/files/${encodeURIComponent(item.id)}/download`;
    fallback.appendChild(link);
    dom.previewBody.appendChild(fallback);
  }

  dom.previewDialog.showModal();
}

/* -- Selection helpers ---------------------------------------------------- */

function itemFromCard(card) {
  return card ? findItem(card.dataset.id) : null;
}

function selectOnly(item) {
  state.selected.clear();
  state.selected.add(item.id);
  renderSelectionBar();
  for (const card of dom.fileArea.querySelectorAll(".file-card")) {
    const selected = card.dataset.id === item.id;
    card.classList.toggle("selected", selected);
    const checkbox = card.querySelector('input[type="checkbox"]');
    if (checkbox) checkbox.checked = selected;
  }
}

function selectAll() {
  const items = currentSource();
  if (items.length === 0) return;
  state.selected = new Set(items.map((item) => item.id));
  for (const card of dom.fileArea.querySelectorAll(".file-card")) {
    card.classList.add("selected");
    const checkbox = card.querySelector('input[type="checkbox"]');
    if (checkbox) checkbox.checked = true;
  }
  renderSelectionBar();
}

function actionsForContext() {
  const selected = selectedItems();
  if (selected.length) return selected;
  return state.contextNode ? [state.contextNode] : [];
}

/* -- Item activation ------------------------------------------------------ */

function activateItem(item) {
  if (!item) return;
  if (item.kind === "folder") {
    navigateFolder(item.id);
    return;
  }
  openPreview(item);
}

/* -- Keyboard shortcuts --------------------------------------------------- */

function isTypingTarget(target) {
  if (!target) return false;
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target.isContentEditable
  );
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    hideMenus();
    closeSidebar();
    return;
  }
  if (isTypingTarget(event.target)) return;

  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
    event.preventDefault();
    selectAll();
    return;
  }
  if (event.key === "Delete" && state.selected.size > 0) {
    event.preventDefault();
    openDelete(selectedItems());
  }
});

/* -- File area events ----------------------------------------------------- */

const coarsePointer = window.matchMedia("(pointer: coarse)").matches;

dom.fileArea.addEventListener("click", (event) => {
  const menuButton = event.target.closest("[data-menu]");
  if (menuButton) {
    event.stopPropagation();
    const item = findItem(menuButton.dataset.menu);
    if (!item) return;
    const rect = menuButton.getBoundingClientRect();
    openContextMenu(item, rect.right - 210, rect.bottom + 4);
    return;
  }

  const checkArea = event.target.closest(".file-check, [data-select]");
  if (checkArea) {
    event.stopPropagation();
    return;
  }

  const card = event.target.closest(".file-card");
  if (!card) {
    if (state.selected.size) clearSelection();
    return;
  }
  const item = itemFromCard(card);
  if (!item) return;

  if (coarsePointer) {
    activateItem(item);
    return;
  }

  if (event.ctrlKey || event.metaKey || event.shiftKey) {
    toggleSelection(item.id);
    return;
  }
  selectOnly(item);
});

dom.fileArea.addEventListener("dblclick", (event) => {
  if (coarsePointer) return;
  if (event.target.closest("button:not(.file-open), input, .file-check")) return;
  const card = event.target.closest(".file-card");
  if (card) activateItem(itemFromCard(card));
});

dom.fileArea.addEventListener("contextmenu", (event) => {
  const card = event.target.closest(".file-card");
  if (!card) return;
  event.preventDefault();
  const item = itemFromCard(card);
  if (item) openContextMenu(item, event.clientX, event.clientY);
});

dom.fileArea.addEventListener("change", (event) => {
  const checkbox = event.target.closest("[data-select]");
  if (checkbox) toggleSelection(checkbox.dataset.select, checkbox.checked);
});

dom.fileArea.addEventListener("keydown", (event) => {
  const card = event.target.closest(".file-card");
  if (!card) return;
  const item = itemFromCard(card);
  if (!item) return;
  if (event.key === "Enter") {
    event.preventDefault();
    activateItem(item);
  } else if (event.key === " ") {
    event.preventDefault();
    toggleSelection(item.id);
  } else if (event.key === "Delete") {
    event.preventDefault();
    openDelete(state.selected.size ? selectedItems() : [item]);
  } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const cards = Array.from(dom.fileArea.querySelectorAll(".file-card"));
    const index = cards.indexOf(card);
    const next = cards[index + (event.key === "ArrowDown" ? 1 : -1)];
    const nextOpen = next ? next.querySelector(".file-open") : null;
    if (nextOpen) nextOpen.focus();
  }
});

/* -- Dragging items ------------------------------------------------------- */

function dragIdsFor(item) {
  if (state.selected.has(item.id) && state.selected.size > 1) {
    return selectedItems().map((entry) => entry.id);
  }
  return [item.id];
}

dom.fileArea.addEventListener("dragstart", (event) => {
  const card = event.target.closest(".file-card");
  if (!card) return;
  const item = itemFromCard(card);
  if (!item) return;
  const ids = dragIdsFor(item);
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData(NODE_MIME, JSON.stringify(ids));
  event.dataTransfer.setData("text/plain", ids.join(","));
  hideMenus();
});

dom.fileArea.addEventListener("dragover", (event) => {
  if (!hasNodes(event)) return;
  const card = event.target.closest(".file-card");
  if (!card || card.dataset.kind !== "folder") return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  for (const other of dom.fileArea.querySelectorAll(".drop-target")) {
    if (other !== card) other.classList.remove("drop-target");
  }
  card.classList.add("drop-target");
});

dom.fileArea.addEventListener("dragleave", (event) => {
  const card = event.target.closest(".file-card");
  if (card) card.classList.remove("drop-target");
});

dom.fileArea.addEventListener("drop", async (event) => {
  const card = event.target.closest(".file-card");
  if (!card || card.dataset.kind !== "folder") return;
  if (!hasNodes(event)) return;
  event.preventDefault();
  event.stopPropagation();
  card.classList.remove("drop-target");
  hideDropOverlay();
  dragDepth = 0;

  let ids = [];
  try {
    ids = JSON.parse(event.dataTransfer.getData(NODE_MIME) || "[]");
  } catch (error) {
    ids = [];
  }
  if (!Array.isArray(ids) || ids.length === 0) return;
  const target = card.dataset.id;
  if (ids.includes(target)) return;
  await moveNodes(ids, target);
});

/* -- Breadcrumbs as drop targets ----------------------------------------- */

dom.breadcrumbs.addEventListener("dragover", (event) => {
  if (!hasNodes(event)) return;
  const crumb = event.target.closest(".crumb");
  if (!crumb || !crumb.dataset.dropId) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  crumb.classList.add("drop-target");
});

dom.breadcrumbs.addEventListener("dragleave", (event) => {
  const crumb = event.target.closest(".crumb");
  if (crumb) crumb.classList.remove("drop-target");
});

dom.breadcrumbs.addEventListener("drop", async (event) => {
  const crumb = event.target.closest(".crumb");
  if (!crumb || !crumb.dataset.dropId) return;
  event.preventDefault();
  crumb.classList.remove("drop-target");
  let ids = [];
  try {
    ids = JSON.parse(event.dataTransfer.getData(NODE_MIME) || "[]");
  } catch (error) {
    ids = [];
  }
  if (!Array.isArray(ids) || ids.length === 0) return;
  await moveNodes(ids, crumb.dataset.dropId);
});

/* -- External file drop --------------------------------------------------- */

dom.dropZone.addEventListener("dragenter", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  dragDepth += 1;
  showDropOverlay();
});

dom.dropZone.addEventListener("dragover", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
});

dom.dropZone.addEventListener("dragleave", (event) => {
  if (!hasFiles(event)) return;
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) hideDropOverlay();
});

dom.dropZone.addEventListener("drop", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  dragDepth = 0;
  hideDropOverlay();
  if (event.dataTransfer.files.length) enqueueFiles(event.dataTransfer.files);
});

window.addEventListener("dragover", (event) => {
  if (hasFiles(event)) event.preventDefault();
});

window.addEventListener("drop", (event) => {
  if (!hasFiles(event)) return;
  event.preventDefault();
  dragDepth = 0;
  hideDropOverlay();
});

/* -- Menus ---------------------------------------------------------------- */

dom.contextMenu.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  const items = actionsForContext();
  const item = items[0];
  hideMenus();
  if (!item) return;

  if (action === "open") {
    activateItem(item);
  } else if (action === "download") {
    downloadItems(items);
  } else if (action === "rename") {
    openRename(item);
  } else if (action === "move") {
    openMove(items);
  } else if (action === "delete") {
    openDelete(items);
  }
});

const SORT_LABELS = {
  name: "Name",
  modified: "Modified",
  size: "Size",
  type: "Type",
};

function updateSortMenu() {
  dom.sortLabel.textContent = SORT_LABELS[state.sort] || "Name";
  for (const option of dom.sortMenu.querySelectorAll("button[data-sort]")) {
    option.setAttribute(
      "aria-checked",
      option.dataset.sort === state.sort ? "true" : "false",
    );
  }
}

dom.sortMenu.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-sort]");
  if (!button) return;
  state.sort = button.dataset.sort;
  storeSet("discdrive-sort", state.sort);
  updateSortMenu();
  hideMenus();
  render();
});

document.addEventListener("click", (event) => {
  if (
    !dom.contextMenu.classList.contains("hidden") &&
    !dom.contextMenu.contains(event.target)
  ) {
    dom.contextMenu.classList.add("hidden");
  }
  if (
    !dom.sortMenu.classList.contains("hidden") &&
    !dom.sortMenu.contains(event.target) &&
    !dom.sortBtn.contains(event.target)
  ) {
    dom.sortMenu.classList.add("hidden");
  }
});

window.addEventListener("scroll", hideMenus, { passive: true });
window.addEventListener("resize", hideMenus);

/* -- Toolbar -------------------------------------------------------------- */

function setView(view) {
  state.view = view === "list" ? "list" : "grid";
  storeSet("discdrive-view", state.view);
  updateViewButton();
  render();
}

dom.gridViewBtn.addEventListener("click", () => setView("grid"));
dom.listViewBtn.addEventListener("click", () => setView("list"));

function updateViewButton() {
  const isGrid = state.view === "grid";
  dom.gridViewBtn.setAttribute("aria-pressed", isGrid ? "true" : "false");
  dom.listViewBtn.setAttribute("aria-pressed", isGrid ? "false" : "true");
}

dom.sortBtn.addEventListener("click", (event) => {
  event.stopPropagation();
  const rect = dom.sortBtn.getBoundingClientRect();
  if (dom.sortMenu.classList.contains("hidden")) {
    positionMenu(dom.sortMenu, rect.right - 210, rect.bottom + 4);
    dom.sortBtn.setAttribute("aria-expanded", "true");
  } else {
    hideMenus();
  }
});

/* -- Tooltips ------------------------------------------------------------- */

let tooltipTarget = null;

function showTooltip(target) {
  const text = target.dataset.tooltip;
  if (!text || !dom.tooltip) return;
  tooltipTarget = target;
  dom.tooltip.textContent = text;
  dom.tooltip.classList.remove("hidden");
  const targetRect = target.getBoundingClientRect();
  const tipRect = dom.tooltip.getBoundingClientRect();
  const left = Math.max(
    8,
    Math.min(
      targetRect.left + targetRect.width / 2 - tipRect.width / 2,
      window.innerWidth - tipRect.width - 8,
    ),
  );
  let top = targetRect.top - tipRect.height - 8;
  if (top < 8) top = targetRect.bottom + 8;
  dom.tooltip.style.left = `${left}px`;
  dom.tooltip.style.top = `${top}px`;
}

function hideTooltip() {
  tooltipTarget = null;
  if (dom.tooltip) dom.tooltip.classList.add("hidden");
}

document.addEventListener("pointerover", (event) => {
  const target = event.target.closest("[data-tooltip]");
  if (target) showTooltip(target);
});

document.addEventListener("pointerout", (event) => {
  if (!tooltipTarget) return;
  const target = event.target.closest("[data-tooltip]");
  if (target === tooltipTarget) hideTooltip();
});

document.addEventListener("focusin", (event) => {
  const target = event.target.closest("[data-tooltip]");
  if (target) showTooltip(target);
});

document.addEventListener("focusout", () => hideTooltip());
document.addEventListener("click", hideTooltip);
window.addEventListener("scroll", hideTooltip, { passive: true });
window.addEventListener("resize", hideTooltip);

/* -- Search --------------------------------------------------------------- */

function updateSearchControls() {
  dom.clearSearch.classList.toggle("hidden", !dom.searchInput.value);
}

function exitSearch() {
  const hash = folderHash(state.folderId);
  if (window.location.hash !== hash) {
    history.replaceState(null, "", hash);
  }
  loadFolder(state.folderId);
}

dom.searchInput.addEventListener("input", () => {
  updateSearchControls();
  window.clearTimeout(searchTimer);
  const query = dom.searchInput.value.trim();
  if (!query) {
    if (state.searchResults !== null) {
      exitSearch();
    }
    return;
  }
  searchTimer = window.setTimeout(() => {
    runSearch(query, true);
  }, 260);
});

dom.searchInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    const query = dom.searchInput.value.trim();
    window.clearTimeout(searchTimer);
    if (query) runSearch(query, true);
  } else if (event.key === "Escape") {
    dom.searchInput.value = "";
    updateSearchControls();
    if (state.searchResults !== null) exitSearch();
  }
});

dom.clearSearch.addEventListener("click", () => {
  dom.searchInput.value = "";
  updateSearchControls();
  dom.searchInput.focus();
  if (state.searchResults !== null) exitSearch();
});

/* -- Theme, navigation and sidebar --------------------------------------- */

dom.themeBtn.addEventListener("click", () => {
  window.DiscDriveTheme.toggle();
  updateThemeIcon();
});

dom.menuBtn.addEventListener("click", openSidebar);
dom.closeSidebar.addEventListener("click", closeSidebar);
dom.scrim.addEventListener("click", closeSidebar);

for (const item of navItems) {
  item.addEventListener("click", () => {
    if (item.dataset.nav === "drive") {
      navigateFolder("root");
    } else if (item.dataset.nav === "stats") {
      window.location.hash = "#/stats";
    }
    closeSidebar();
  });
}

/* -- Uploads panel -------------------------------------------------------- */

function triggerUpload() {
  if (state.config && !state.config.configured) {
    showSnackbar("Add at least one DISCORD_WEBHOOKS URL to .env and restart.");
    return;
  }
  dom.fileInput.click();
}

dom.uploadBtn.addEventListener("click", triggerUpload);
if (dom.fabUpload) dom.fabUpload.addEventListener("click", triggerUpload);

dom.emptyUpload.addEventListener("click", () => {
  if (state.config && !state.config.configured) {
    showSnackbar("Add at least one DISCORD_WEBHOOKS URL to .env and restart.");
    return;
  }
  dom.fileInput.click();
});

dom.fileInput.addEventListener("change", () => {
  enqueueFiles(dom.fileInput.files);
  dom.fileInput.value = "";
});

dom.newFolderBtn.addEventListener("click", openFolderDialog);
dom.emptyFolder.addEventListener("click", openFolderDialog);

dom.uploadToggle.addEventListener("click", () => {
  dom.uploadPanel.classList.toggle("collapsed");
  const collapsed = dom.uploadPanel.classList.contains("collapsed");
  const icon = dom.uploadToggle.querySelector("i");
  if (icon) icon.textContent = collapsed ? "expand_less" : "expand_more";
  dom.uploadToggle.dataset.tooltip = collapsed ? "Expand uploads" : "Collapse uploads";
  dom.uploadToggle.setAttribute("aria-label", dom.uploadToggle.dataset.tooltip);
  updateFabState();
});

dom.uploadClear.addEventListener("click", clearFinishedUploads);

window.addEventListener("beforeunload", (event) => {
  // Only warn while a file has not reached the server yet. Once it has been
  // sent, the server keeps uploading to Discord in the background and the
  // page can be closed safely (the next visit resumes the progress bar).
  const unsent = Array.from(state.uploads.values()).some(
    (entry) =>
      entry.status === "queued" ||
      (entry.status === "uploading" && !entry.sentToServer),
  );
  if (!unsent) return;
  event.preventDefault();
  event.returnValue = "";
});

/* -- Selection bar -------------------------------------------------------- */

dom.clearSelection.addEventListener("click", clearSelection);

dom.downloadSelected.addEventListener("click", () => {
  downloadItems(selectedItems());
});

dom.moveSelected.addEventListener("click", () => {
  openMove(selectedItems());
});

dom.deleteSelected.addEventListener("click", () => {
  openDelete(selectedItems());
});

/* -- Dialogs -------------------------------------------------------------- */

document.addEventListener("click", (event) => {
  const closer = event.target.closest("[data-close]");
  if (!closer) return;
  const dialog = closer.closest("dialog");
  if (dialog) dialog.close();
});

dom.folderForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = dom.folderName.value.trim();
  if (!name) return;
  const submit = dom.folderForm.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  try {
    await api("/api/folders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, parent_id: state.folderId }),
    });
    dom.folderDialog.close();
    showSnackbar(`Folder “${name}” created`);
    await refreshCurrent();
    loadStats();
  } catch (error) {
    showSnackbar(`Could not create folder: ${error.message}`);
  } finally {
    if (submit) submit.disabled = false;
  }
});

dom.renameForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const item = state.renameTarget;
  const name = dom.renameName.value.trim();
  if (!item || !name) return;
  const submit = dom.renameForm.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  try {
    await api(`/api/nodes/${encodeURIComponent(item.id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    dom.renameDialog.close();
    showSnackbar(`Renamed to “${name}”`);
    await refreshCurrent();
  } catch (error) {
    showSnackbar(`Could not rename: ${error.message}`);
  } finally {
    if (submit) submit.disabled = false;
  }
});

dom.moveForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const ids = state.moveTargets.map((item) => item.id);
  if (!ids.length) {
    dom.moveDialog.close();
    return;
  }
  const target = state.moveFolderId;
  dom.moveDialog.close();
  await moveNodes(ids, target);
});

dom.deleteConfirm.addEventListener("click", async () => {
  const items = state.deleteTargets;
  if (!items.length) {
    dom.deleteDialog.close();
    return;
  }
  dom.deleteConfirm.disabled = true;
  const results = await Promise.allSettled(
    items.map((item) =>
      api(`/api/nodes/${encodeURIComponent(item.id)}`, { method: "DELETE" }),
    ),
  );
  dom.deleteConfirm.disabled = false;
  dom.deleteDialog.close();
  clearSelection();
  await refreshCurrent();
  loadStats();
  const failed = results.filter((result) => result.status === "rejected");
  if (failed.length) {
    showSnackbar(`Could not delete ${failed.length} item(s): ${failed[0].reason.message}`);
  } else {
    showSnackbar(
      `Deleted ${items.length} item${items.length === 1 ? "" : "s"}`,
    );
  }
});

dom.statsBtn.addEventListener("click", () => {
  if (window.location.hash === "#/stats") {
    if (!dom.statsDialog.open) openStatsDialog();
    return;
  }
  window.location.hash = "#/stats";
});

dom.storageDetails.addEventListener("click", () => {
  closeSidebar();
  window.location.hash = "#/stats";
});

dom.statsDialog.addEventListener("close", () => {
  if (window.location.hash === "#/stats") {
    const hash = folderHash(state.folderId);
    history.replaceState(null, "", hash);
    navigateFolder(state.folderId);
  }
  updateNav(state.searchResults !== null ? null : "drive");
});

dom.previewDialog.addEventListener("close", () => {
  previewToken += 1;
  stopPreviewMedia();
  dom.previewBody.replaceChildren();
});

if (dom.openSetupBtn) {
  dom.openSetupBtn.addEventListener("click", () => {
    openSetupDialog();
  });
}

if (dom.dismissKeyBanner) {
  dom.dismissKeyBanner.addEventListener("click", () => {
    dom.keyBackupBanner.classList.add("hidden");
    if (state.config && state.config.key_path) {
      storeSet("discdrive-key-banner-dismissed", String(state.config.key_path));
    }
  });
}

if (dom.setupDialog) {
  dom.setupDialog.addEventListener("cancel", (event) => {
    if (state.config && state.config.needs_setup) {
      event.preventDefault();
    }
  });
}

if (dom.setupToggleToken && dom.setupBotToken) {
  dom.setupToggleToken.addEventListener("click", () => {
    const hidden = dom.setupBotToken.type === "password";
    dom.setupBotToken.type = hidden ? "text" : "password";
    const icon = dom.setupToggleToken.querySelector("i");
    if (icon) icon.textContent = hidden ? "visibility_off" : "visibility";
    const label = hidden ? "Hide bot token" : "Show bot token";
    dom.setupToggleToken.setAttribute("aria-label", label);
    dom.setupToggleToken.dataset.tooltip = label;
  });
}

if (dom.setupForm) {
  dom.setupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    showSetupError("");
    const webhooks = dom.setupWebhooks ? dom.setupWebhooks.value.trim() : "";
    const botToken = dom.setupBotToken ? dom.setupBotToken.value.trim() : "";
    const videoEncoder = dom.setupVideoEncoder
      ? dom.setupVideoEncoder.value
      : "libx264";
    if (!dom.setupKeyAck || !dom.setupKeyAck.checked) {
      showSetupError(
        "Confirm that you have saved a backup copy of discdrive.key in a safe place.",
      );
      if (dom.setupKeyAck) dom.setupKeyAck.focus();
      return;
    }
    if (!webhooks) {
      showSetupError("Add at least one Discord webhook URL.");
      if (dom.setupWebhooks) dom.setupWebhooks.focus();
      return;
    }
    const labelSpan = dom.setupSubmit && dom.setupSubmit.querySelector("span");
    if (dom.setupSubmit) dom.setupSubmit.disabled = true;
    if (labelSpan) labelSpan.textContent = "Saving…";
    try {
      const data = await api("/api/setup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          webhooks,
          bot_token: botToken,
          video_encoder: videoEncoder,
        }),
      });
      state.config = data.config;
      if (state.config && state.config.key_path) {
        storeSet("discdrive-key-banner-dismissed", String(state.config.key_path));
      }
      if (dom.setupWebhooks) dom.setupWebhooks.value = "";
      if (dom.setupBotToken) dom.setupBotToken.value = "";
      dom.setupDialog.close();
      updateSetupBanners();
      showSnackbar("Setup complete. DiscDrive is ready.");
      loadStats();
      await refreshCurrent();
    } catch (error) {
      showSetupError(error.message);
    } finally {
      if (dom.setupSubmit) dom.setupSubmit.disabled = false;
      if (labelSpan) labelSpan.textContent = "Save & continue";
    }
  });
}

/* -- Routing and start ---------------------------------------------------- */

window.addEventListener("hashchange", () => {
  route();
});

function updateAppBarOnScroll() {
  if (!dom.appBar) return;
  dom.appBar.classList.toggle("scrolled", window.scrollY > 4);
}

window.addEventListener("scroll", updateAppBarOnScroll, { passive: true });

async function start() {
  updateThemeIcon();
  updateViewButton();
  updateSortMenu();
  updateSearchControls();
  updateAppBarOnScroll();

  try {
    await loadConfig();
  } catch (error) {
    showSnackbar(`Could not read configuration: ${error.message}`);
  }
  loadStats();
  await route();
  if (state.config && state.config.needs_setup) {
    await openSetupDialog();
    return;
  }
  await resumeServerUploads();
}

start();
