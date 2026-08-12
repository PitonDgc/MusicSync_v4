// ===== STATE =====
const state = {
  tracks: [],
  folders: new Set(),
  currentTrack: null,
  currentIndex: -1,
  queue: [],
  shuffleHistory: [],
  isPlaying: false,
  shuffle: localStorage.getItem('shuffleMode') === '1',
  repeat: localStorage.getItem('repeatMode') || 'none',
  volume: 0.8,
  muted: false,
  prevVolume: 0.8,
  currentView: 'library',
  currentList: [],
  libraryTotal: 0,
  libraryHasMore: false,
  libraryLoading: false,
  libraryOffset: 0,
  playlistTotal: 0,
  playlistHasMore: false,
  playlistLoading: false,
  playlistOffset: 0,
  playlistChunkSize: 250,
  libraryChunkSize: 250
};

// ===== LIGHTWEIGHT FRONTEND STORE =====
// Минимальная модель данных для рендеринга списков. Массив `library` ссылается
// на тот же набор объектов, что и `state.tracks`, но рендер читает только store,
// чтобы не зависеть от деталей внутреннего состояния.
const store = {
  library: [],
  currentPath: null,
  playing: false,
};

function syncStore() {
  store.library = state.tracks;
  store.currentPath = state.currentTrack ? state.currentTrack.path : null;
  store.playing = state.isPlaying;
}

let libSort = localStorage.getItem('libSort') || 'title';
let plSort = { 'order': 'title', 'added': 'new', 'title': 'title', 'new': 'new' }[localStorage.getItem('plSort')] || 'title';

// ===== AUTH =====
const _origFetch = window.fetch;
window.fetch = async function (input, init) {
  const res = await _origFetch(input, init);
  const url = String(typeof input === 'string' ? input : input.url);
  if (res.status === 401 && !url.startsWith('/api/auth')) {
    showLogin();
  }
  return res;
};

function authMode() {
  const reg = document.getElementById('authRegisterCard');
  return reg && !reg.classList.contains('hidden') ? 'register' : 'login';
}

function switchAuthMode(mode) {
  const loginCard = document.getElementById('authLoginCard');
  const regCard = document.getElementById('authRegisterCard');
  if (loginCard) loginCard.classList.toggle('hidden', mode !== 'login');
  if (regCard) regCard.classList.toggle('hidden', mode !== 'register');
  clearAuthErrors();
  const focusId = mode === 'register' ? 'regUsername' : 'loginUsername';
  const u = document.getElementById(focusId);
  if (u && !u.value) u.focus();
}

function showLogin() {
  const ov = document.getElementById('loginOverlay');
  if (!ov) return;
  ov.classList.remove('hidden');
  const loading = document.getElementById('loading');
  if (loading) loading.classList.add('hidden');
  switchAuthMode('login');
}

function hideLogin() {
  const ov = document.getElementById('loginOverlay');
  if (ov) ov.classList.add('hidden');
}

function clearAuthErrors() {
  ['loginError', 'registerError'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.add('hidden');
  });
}

function showLoginError(msg) {
  const id = authMode() === 'register' ? 'registerError' : 'loginError';
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = msg;
  el.classList.remove('hidden');
}

function _authSubmitBtn() {
  return document.getElementById(authMode() === 'register' ? 'registerBtn' : 'loginBtn');
}

async function _authRequest(path, username, password) {
  const btn = _authSubmitBtn();
  if (btn) btn.disabled = true;
  try {
    const res = await _origFetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || 'Не удалось выполнить запрос');
    hideLogin();
    location.reload();
  } catch (e) {
    showLoginError(e.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function doLogin() {
  const username = document.getElementById('loginUsername').value.trim();
  const password = document.getElementById('loginPassword').value;
  if (!username || !password) {
    showLoginError('Введите имя пользователя и пароль');
    return;
  }
  _authRequest('/api/auth/login', username, password);
}

function doRegister() {
  const username = document.getElementById('regUsername').value.trim();
  const password = document.getElementById('regPassword').value;
  const password2 = document.getElementById('regPassword2').value;
  if (!username || !password) {
    showLoginError('Введите имя пользователя и пароль');
    return;
  }
  if (!/^[a-zA-Z0-9_.\-]{3,32}$/.test(username)) {
    showLoginError('Имя пользователя: 3–32 символа, буквы/цифры/точка/дефис/подчёркивание');
    return;
  }
  if (password.length < 4 || password.length > 64) {
    showLoginError('Пароль должен быть от 4 до 64 символов');
    return;
  }
  if (password !== password2) {
    showLoginError('Пароли не совпадают');
    return;
  }
  _authRequest('/api/auth/register', username, password);
}

function logout() {
  _origFetch('/api/auth/logout', { method: 'POST' })
    .catch(() => {})
    .finally(() => location.reload());
}

let MS_USER = null;
let msMusicFolder = 'Music';
function isAdmin() {
  return !!(MS_USER && MS_USER.role === 'admin');
}

function applyRoleUI() {
  const admin = isAdmin();
  document.body.classList.toggle('is-admin', admin);
}

// ===== HELPERS =====
function escapeHtml(str) {
  const d = document.createElement('div');
  d.textContent = str || '';
  return d.innerHTML;
}

function attr(s) {
  return escapeHtml(s).replace(/"/g, '&quot;');
}

const ICONS = {
  play: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>',
  pause: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>',
  prev: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M6 6h2v12H6zm3.5 6 8.5 6V6z"/></svg>',
  next: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z"/></svg>',
  shuffle: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M10.59 9.17 5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z"/></svg>',
  repeat: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4z"/></svg>',
  repeat_one: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4zm-4-2V9h-1l-2 1v1h1.5v4H13z"/></svg>',
  volume_high: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>',
  volume_mid: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M18.5 12c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM5 9v6h4l5 5V4L9 9H5z"/></svg>',
  volume_mute: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51C20.63 14.91 21 13.5 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3 3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06c1.38-.31 2.63-.95 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4 9.91 6.09 12 8.18V4z"/></svg>',
  queue: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6zm16-4H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-1 9h-4v4h-2v-4H9V9h4V5h2v4h4v2z"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M15.5 14h-.79l-.28-.27C15.41 12.59 16 11.11 16 9.5 16 5.91 13.09 3 9.5 3S3 5.91 3 9.5 5.91 16 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg>',
  settings: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z"/></svg>',
  music: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 3v10.55c-.59-.34-1.27-.55-2-.55-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4V7h4V3h-6z"/></svg>',
  folder: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M10 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z"/></svg>',
  close: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M19 6.41 17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg>',
  chevron_up: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7.41 15.41 12 10.83l4.59 4.58L18 14l-6-6-6 6z"/></svg>',
  timer: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67V7z"/></svg>',
  playlist_add: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M14 10H2v2h12v-2zm0-4H2v2h12V6zm4 8v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zM2 16h8v-2H2v2z"/></svg>',
  link: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3.9 12c0-1.71 1.39-3.1 3.1-3.1h4V7H7c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-1.9H7c-1.71 0-3.1-1.39-3.1-3.1zM8 13h8v-2H8v2zm9-6h-4v1.9h4c1.71 0 3.1 1.39 3.1 3.1s-1.39 3.1-3.1 3.1h-4V17h4c2.76 0 5-2.24 5-5s-2.24-5-5-5z"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>',
  download: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/></svg>',
  ban: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.42 0-8-3.58-8-8 0-1.85.63-3.55 1.69-4.9L16.9 18.31C15.55 19.37 13.85 20 12 20zm6.31-3.1L7.1 5.69C8.45 4.63 10.15 4 12 4c4.42 0 8 3.58 8 8 0 1.85-.63 3.55-1.69 4.9z"/></svg>',
  refresh: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg>',
  chevron_right: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M10 6 8.59 7.41 13.17 12l-4.58 4.59L10 18l6-6z"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></svg>',
  sparkles: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M19 3l.8 2.2L22 6l-2.2.8L19 9l-.8-2.2L16 6l2.2-.8L19 3zM10 5l1.6 4.4L16 11l-4.4 1.6L10 17l-1.6-4.4L4 11l4.4-1.6L10 5zm9 10l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/></svg>',
  arrow_up: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M4 12l1.41 1.41L11 7.83V20h2V7.83l5.58 5.59L20 12l-8-8-8 8z"/></svg>',
  shuffle_big: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M10.59 9.17 5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z"/></svg>',
  info: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M11 17h2v-6h-2v6zm1-15C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm0-14a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/></svg>',
};

function icon(name) {
  return ICONS[name] || '';
}

function formatTime(s) {
  if (!s || isNaN(s)) return '0:00';
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return m + ':' + (sec < 10 ? '0' : '') + sec;
}

function coverQuery(t, size) {
  const params = [];
  if (t && t.mtime_ns) params.push('v=' + t.mtime_ns);
  params.push('size=' + (size || 'thumb'));
  return '?' + params.join('&');
}

function coverMarkup(t, size) {
  return t && t.has_cover
    ? `<img src="/api/cover/${encodeURIComponent(t.path)}${coverQuery(t, size)}" alt="" loading="lazy" onerror="this.style.display='none'">`
    : '';
}

// ===== VIRTUALIZED TRACK LIST (Library) =====
const TRACK_ROW_HEIGHT = 64;
let libraryVList = null;

function coverSrc(t, size) {
  if (!t || !t.has_cover) return null;
  return '/api/cover/' + encodeURIComponent(t.path) + coverQuery(t, size);
}

function makeTrackRowEl() {
  const tpl = document.createElement('template');
  tpl.innerHTML = `
  <div class="track-item" data-index="0" data-path="" data-play="">
    <span class="track-drag-handle" draggable="true" title="Перетащить в плейлист" onclick="event.stopPropagation()"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M9 5h2v2H9zM13 5h2v2h-2zM9 11h2v2H9zM13 11h2v2h-2zM9 17h2v2H9zM13 17h2v2h-2z"/></svg></span>
    <span class="track-num"></span>
    <div class="track-cover"><img alt="" loading="lazy" onerror="this.style.display='none'"><div class="track-cover-state"></div></div>
    <div class="track-info">
      <div class="track-title" data-path="" onclick="event.stopPropagation();openNowPanel(this.dataset.path)" title="Открыть текст и информацию"></div>
      <div class="track-artist artist-link" data-artist="" title="Открыть страницу исполнителя" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)"></div>
    </div>
    <span class="track-album"></span>
    <span class="track-duration"></span>
  </div>`;
  return tpl.content.firstElementChild;
}

function renderTrackRow(el, t, i) {
  const cur = store.currentPath;
  const isCur = t.path === cur;
  el.dataset.index = i;
  el.dataset.path = t.path;
  el.dataset.play = t.path;
  el.classList.toggle('active', isCur);

  const num = el.querySelector('.track-num');
  if (num) num.textContent = i + 1;

  const titleEl = el.querySelector('.track-title');
  if (titleEl) {
    titleEl.dataset.path = t.path;
    titleEl.textContent = t.title || t.filename || '';
  }

  const artistEl = el.querySelector('.track-artist');
  if (artistEl) {
    artistEl.dataset.artist = t.artist || '';
    artistEl.classList.toggle('artist-link', !!t.artist);
    artistEl.textContent = t.artist || 'Неизвестный';
  }

  const albumEl = el.querySelector('.track-album');
  if (albumEl) albumEl.textContent = t.album || '';

  const durEl = el.querySelector('.track-duration');
  if (durEl) durEl.textContent = formatTime(t.duration);

  const img = el.querySelector('.track-cover img');
  const src = coverSrc(t);
  if (img) {
    if (src) {
      if (img.dataset.src !== src) { img.src = src; img.dataset.src = src; }
      img.style.display = '';
    } else {
      img.style.display = 'none';
    }
  }

  const stateEl = el.querySelector('.track-cover-state');
  if (stateEl) {
    stateEl.innerHTML = isCur ? (store.playing ? icon('pause') : icon('play')) : '';
    stateEl.classList.toggle('visible', isCur);
  }
}

function ensureLibraryVList() {
  if (libraryVList) return libraryVList;
  const el = document.getElementById('libraryList');
  if (!el) return null;
  el.innerHTML = '';
  libraryVList = new VirtualList(el, {
    rowHeight: TRACK_ROW_HEIGHT,
    overscan: 10,
    createRow: makeTrackRowEl,
    renderRow: renderTrackRow,
  });
  return libraryVList;
}

// ===== SETTINGS / FOLDER PICKER =====
let browsePath = '';
let browseList = [];

async function openSettings() {
  document.getElementById('settingsModal').classList.remove('hidden');
  switchSettingsTab(isAdmin() ? 'folder' : 'selections');
  if (isAdmin()) {
    try {
      const res = await fetch('/api/musicsync_path');
      const data = await res.json();
      document.getElementById('settingsPath').textContent = data.path;
    } catch (e) {
      document.getElementById('settingsPath').textContent = '—';
    }
    document.getElementById('settingsPathInput').value = '';
    browsePath = '';
    await renderBrowser();
  }
  renderSelStatusPanel();
}

function switchSettingsTab(name) {
  const tabs = { folder: 'settingsTabFolder', selections: 'settingsTabSelections', themes: 'settingsTabThemes' };
  const pages = { folder: 'settingsPageFolder', selections: 'settingsPageSelections', themes: 'settingsPageThemes' };
  Object.entries(tabs).forEach(([key, tabId]) => {
    document.getElementById(tabId).classList.toggle('active', key === name);
  });
  Object.entries(pages).forEach(([key, pageId]) => {
    document.getElementById(pageId).classList.toggle('hidden', key !== name);
  });
  if (name === 'themes') renderThemeList();
}

function closeSettings(e) {
  if (e && e.target !== e.currentTarget) return;
  document.getElementById('settingsModal').classList.add('hidden');
}

// ===== THEMES =====
const THEME_DEFAULTS = {
  '--bg-app': '#07080d',
  '--bg-surface': '#0d1018',
  '--bg-elevated': '#121625',
  '--bg-control': '#151a27',
  '--bg-hover': '#1a2133',
  '--text-primary': '#f2f3f8',
  '--text-secondary': '#9aa3b5',
  '--text-muted': '#5d6679',
  '--accent': '#8b5cf6',
  '--accent-2': '#ec4899',
  '--btn-primary-bg': '#8b5cf6',
  '--slider-track': '#272e42',
  '--slider-thumb': '#f2f3f8',
  '--success': '#10b981',
  '--danger': '#ef4444',
  '--warning': '#f59e0b',
  '--shadow': '0 8px 32px rgba(0, 0, 0, 0.45)',
  '--shadow-lg': '0 16px 48px rgba(0, 0, 0, 0.55)',
};

const THEME_TOKENS = [
  { group: 'Фон', tokens: [
    { key: '--bg-app', label: 'Приложение' },
    { key: '--bg-surface', label: 'Панели' },
    { key: '--bg-elevated', label: 'Карточки и меню' },
    { key: '--bg-control', label: 'Элементы управления' },
    { key: '--bg-hover', label: 'Наведение' },
  ]},
  { group: 'Текст', tokens: [
    { key: '--text-primary', label: 'Основной' },
    { key: '--text-secondary', label: 'Вторичный' },
    { key: '--text-muted', label: 'Приглушённый' },
  ]},
  { group: 'Акцент', tokens: [
    { key: '--accent', label: 'Акцент' },
    { key: '--accent-2', label: 'Второй акцент' },
  ]},
  { group: 'Кнопки и слайдеры', tokens: [
    { key: '--btn-primary-bg', label: 'Основная кнопка' },
    { key: '--slider-track', label: 'Дорожка слайдеров' },
    { key: '--slider-thumb', label: 'Бегунок' },
  ]},
  { group: 'Статусы', tokens: [
    { key: '--success', label: 'Успех' },
    { key: '--danger', label: 'Ошибка' },
    { key: '--warning', label: 'Предупреждение' },
  ]},
];

const BUILTIN_THEMES = [
  { id: 'dark', name: 'Тёмная', scheme: 'dark', builtin: true, vars: {} },
  { id: 'light', name: 'Светлая', scheme: 'light', builtin: true, vars: {
    '--bg-app': '#f5f6fa',
    '--bg-surface': '#eceef4',
    '--bg-elevated': '#ffffff',
    '--bg-control': '#e4e7ef',
    '--bg-hover': '#dfe3ec',
    '--text-primary': '#181b24',
    '--text-secondary': '#5a6478',
    '--text-muted': '#8b94a8',
    '--accent': '#7c3aed',
    '--accent-2': '#db2777',
    '--btn-primary-bg': '#7c3aed',
    '--slider-track': '#d5dae6',
    '--slider-thumb': '#181b24',
    '--success': '#16a34a',
    '--danger': '#dc2626',
    '--warning': '#d97706',
    '--shadow': '0 8px 32px rgba(24, 27, 36, 0.12)',
    '--shadow-lg': '0 16px 48px rgba(24, 27, 36, 0.18)',
  }},
];

let customThemes = [];
let activeThemeId = 'dark';
let expandedThemeId = null;
let autosaveTimers = {};

function themeVarsFor(theme) {
  const vars = {};
  Object.keys(THEME_DEFAULTS).forEach(k => {
    vars[k] = (theme && theme.vars && theme.vars[k]) || THEME_DEFAULTS[k];
  });
  return vars;
}

function getThemesList() {
  return BUILTIN_THEMES.concat(customThemes);
}

function getThemeById(id) {
  return getThemesList().find(t => t.id === id) || null;
}

const THEME_KEYS = [...Object.keys(THEME_DEFAULTS), '--radius', '--radius-lg'];

function applyVarsToRoot(vars, scheme) {
  const root = document.documentElement;
  THEME_KEYS.forEach(k => root.style.removeProperty(k));
  Object.entries(vars || {}).forEach(([k, v]) => root.style.setProperty(k, v));
  const s = scheme || 'dark';
  root.setAttribute('data-theme', s);
  root.style.colorScheme = s;
}

function applyTheme(theme, persist = true) {
  applyVarsToRoot(themeVarsFor(theme), theme ? theme.scheme : 'dark');
  activeThemeId = theme ? theme.id : 'dark';
  if (persist) {
    fetch('/api/themes/active', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ theme_id: activeThemeId }),
    }).catch(() => {});
  }
}

function activateTheme(id) {
  const theme = getThemeById(id);
  if (!theme) return;
  applyTheme(theme);
  renderThemeList();
}

async function loadThemes() {
  try {
    const res = await fetch('/api/themes');
    customThemes = await res.json();
  } catch (e) {
    customThemes = [];
  }
}

async function saveThemeToServer(theme) {
  const res = await fetch('/api/themes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(theme),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Не удалось сохранить тему');
  }
  return res.json();
}

async function deleteThemeFromServer(id) {
  const res = await fetch('/api/themes/' + encodeURIComponent(id), { method: 'DELETE' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Не удалось удалить тему');
  }
}

function themeColorStrip(theme) {
  const vars = themeVarsFor(theme);
  const keys = ['--bg-app', '--bg-surface', '--bg-elevated', '--accent', '--text-primary', '--slider-track'];
  return keys.map(k => `<i style="background:${attr(vars[k])}" title="${escapeHtml(vars[k])}"></i>`).join('');
}

function renderThemeList() {
  const listEl = document.getElementById('themeList');
  if (!listEl) return;
  const items = getThemesList();
  listEl.innerHTML = items.map(t => {
    const isActive = t.id === activeThemeId;
    const isExpanded = expandedThemeId === t.id;
    const badge = t.builtin ? '<span class="theme-badge">встроенная</span>' : '';
    const delBtn = t.builtin ? '' : `<button class="btn btn-sm theme-delete" onclick="deleteTheme('${attr(t.id)}')" title="Удалить">${icon('trash')}</button>`;
    return `<div class="theme-card${isActive ? ' active' : ''}${isExpanded ? ' expanded' : ''}" data-id="${attr(t.id)}">
      <div class="theme-card-main">
        <div class="theme-card-head">
          ${badge}
          <input class="theme-card-name" data-id="${attr(t.id)}" value="${attr(t.name)}" maxlength="60" spellcheck="false" onchange="renameTheme(this)">
        </div>
        <div class="theme-swatches" data-strip="${attr(t.id)}">${themeColorStrip(t)}</div>
        <div class="theme-card-editor${isExpanded ? '' : ' hidden'}" data-editor="${attr(t.id)}">
          <div class="te-groups">${themeGroupsHtml(t)}</div>
        </div>
      </div>
      <div class="theme-card-actions">
        <button class="btn btn-sm" onclick="activateTheme('${attr(t.id)}')">Применить</button>
        <button class="btn btn-sm" onclick="toggleThemeEditor('${attr(t.id)}')">Настройки</button>
        <button class="btn btn-sm" onclick="duplicateTheme('${attr(t.id)}')">Копия</button>
        ${delBtn}
      </div>
    </div>`;
  }).join('');
}

function themeGroupsHtml(theme) {
  const vars = themeVarsFor(theme);
  return THEME_TOKENS.map(g => {
    const rows = g.tokens.map(t => {
      const val = vars[t.key];
      return `<div class="te-row">
        <span class="te-label">${escapeHtml(t.label)}</span>
        <input type="color" class="te-color" data-key="${t.key}" value="${attr(normalizeHex(val))}">
        <input type="text" class="te-hex" data-key="${t.key}" value="${attr(val)}" maxlength="9" spellcheck="false">
        <button class="te-reset" data-key="${t.key}" title="Сбросить к стандарту">↺</button>
      </div>`;
    }).join('');
    return `<div class="te-group"><div class="te-group-title">${escapeHtml(g.group)}</div>${rows}</div>`;
  }).join('');
}

function genThemeId() {
  return 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

function normalizeHex(v) {
  v = String(v || '').trim();
  if (/^#[0-9a-fA-F]{3}$/.test(v)) {
    return '#' + v[1] + v[1] + v[2] + v[2] + v[3] + v[3];
  }
  return /^#[0-9a-fA-F]{6}$/.test(v) ? v : '#ffffff';
}

function applyThemeLive(id) {
  const t = getThemeById(id);
  if (!t) return;
  applyVarsToRoot(themeVarsFor(t), t.scheme);
}

async function toggleThemeEditor(id) {
  let target = getThemeById(id);
  if (!target) return;
  if (target.builtin) {
    const copy = { id: genThemeId(), name: target.name + ' (копия)', scheme: target.scheme, vars: Object.assign({}, target.vars) };
    try {
      await saveThemeToServer(copy);
      await loadThemes();
      target = getThemeById(copy.id) || copy;
    } catch (e) {
      showToast(e.message || 'Не удалось создать копию', 'error');
      return;
    }
  }
  expandedThemeId = expandedThemeId === target.id ? null : target.id;
  renderThemeList();
  if (expandedThemeId) {
    applyThemeLive(expandedThemeId);
    const card = document.querySelector(`.theme-card[data-id="${CSS.escape(expandedThemeId)}"]`);
    if (card) {
      const editor = card.querySelector('.theme-card-editor');
      if (editor) editor.scrollIntoView({ block: 'nearest' });
    }
  }
}

function createTheme() {
  const active = getThemeById(activeThemeId) || BUILTIN_THEMES[0];
  const theme = { id: genThemeId(), name: 'Моя тема', scheme: active.scheme, vars: Object.assign({}, themeVarsFor(active)) };
  saveThemeToServer(theme)
    .then(() => loadThemes())
    .then(() => {
      expandedThemeId = theme.id;
      renderThemeList();
      applyThemeLive(theme.id);
      const card = document.querySelector(`.theme-card[data-id="${CSS.escape(theme.id)}"]`);
      if (card) {
        const nameInput = card.querySelector('.theme-card-name');
        if (nameInput) { nameInput.focus(); nameInput.select(); }
      }
    })
    .catch(e => showToast(e.message || 'Не удалось создать тему', 'error'));
}

function renameTheme(input) {
  const id = input.dataset.id;
  const name = input.value.trim();
  const theme = getThemeById(id);
  if (!theme) return;
  if (!name) {
    input.value = theme.name;
    return;
  }
  if (theme.builtin) {
    const copy = { id: genThemeId(), name: name, scheme: theme.scheme, vars: Object.assign({}, theme.vars) };
    saveThemeToServer(copy)
      .then(() => loadThemes())
      .then(() => renderThemeList())
      .catch(e => showToast(e.message || 'Не удалось сохранить тему', 'error'));
    showToast('Создана копия с новым именем');
    return;
  }
  theme.name = name;
  scheduleThemeSave(theme);
}

function scheduleThemeSave(theme) {
  if (autosaveTimers[theme.id]) clearTimeout(autosaveTimers[theme.id]);
  autosaveTimers[theme.id] = setTimeout(async () => {
    delete autosaveTimers[theme.id];
    try {
      await saveThemeToServer(theme);
    } catch (e) {
      showToast(e.message || 'Не удалось сохранить тему', 'error');
    }
  }, 500);
}

function initThemeEditorEvents() {
  const listEl = document.getElementById('themeList');
  if (!listEl) return;
  listEl.addEventListener('input', (e) => {
    const t = e.target;
    if (!t.classList) return;
    const card = t.closest('.theme-card');
    if (!card) return;
    const id = card.dataset.id;
    const theme = getThemeById(id);
    if (!theme) return;
    if (!(t.classList.contains('te-color') || t.classList.contains('te-hex'))) return;
    const key = t.dataset.key;
    if (!key) return;
    if (t.classList.contains('te-color')) {
      const val = t.value.toLowerCase();
      theme.vars[key] = val;
      const hexEl = card.querySelector(`.te-hex[data-key="${key}"]`);
      if (hexEl) hexEl.value = val;
    } else {
      const val = t.value.trim();
      if (/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(val)) {
        theme.vars[key] = val.toLowerCase();
        const colorEl = card.querySelector(`.te-color[data-key="${key}"]`);
        if (colorEl) colorEl.value = normalizeHex(val);
      }
    }
    applyThemeLive(id);
    const strip = card.querySelector('.theme-swatches');
    if (strip) strip.innerHTML = themeColorStrip(theme);
    scheduleThemeSave(theme);
  });
  listEl.addEventListener('click', (e) => {
    const t = e.target;
    if (!t.classList || !t.classList.contains('te-reset')) return;
    const card = t.closest('.theme-card');
    if (!card) return;
    const id = card.dataset.id;
    const theme = getThemeById(id);
    if (!theme) return;
    const key = t.dataset.key;
    const def = THEME_DEFAULTS[key];
    theme.vars[key] = def;
    const colorEl = card.querySelector(`.te-color[data-key="${key}"]`);
    const hexEl = card.querySelector(`.te-hex[data-key="${key}"]`);
    if (colorEl) colorEl.value = normalizeHex(def);
    if (hexEl) hexEl.value = def;
    applyThemeLive(id);
    const strip = card.querySelector('.theme-swatches');
    if (strip) strip.innerHTML = themeColorStrip(theme);
    scheduleThemeSave(theme);
  });
}

async function duplicateTheme(id) {
  const t = getThemeById(id);
  if (!t) return;
  const copy = { id: genThemeId(), name: t.name + ' (копия)', scheme: t.scheme, vars: Object.assign({}, t.vars) };
  try {
    await saveThemeToServer(copy);
    await loadThemes();
    renderThemeList();
    showToast('Копия создана', 'success');
  } catch (e) {
    showToast(e.message || 'Не удалось создать копию', 'error');
  }
}

async function deleteTheme(id) {
  const t = getThemeById(id);
  if (!t || t.builtin) return;
  if (!confirm('Удалить тему «' + t.name + '»?')) return;
  try {
    if (autosaveTimers[id]) clearTimeout(autosaveTimers[id]);
    delete autosaveTimers[id];
    await deleteThemeFromServer(id);
    await loadThemes();
    if (activeThemeId === id) applyTheme(BUILTIN_THEMES[0]);
    if (expandedThemeId === id) expandedThemeId = null;
    renderThemeList();
    showToast('Тема удалена', 'success');
  } catch (e) {
    showToast(e.message || 'Не удалось удалить тему', 'error');
  }
}

async function exportThemes() {
  try {
    const res = await fetch('/api/themes/export');
    const data = await res.json();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'themes.json';
    a.click();
    URL.revokeObjectURL(a.href);
  } catch (e) {
    showToast('Не удалось экспортировать темы', 'error');
  }
}

async function importThemes(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  try {
    const text = await file.text();
    const data = JSON.parse(text);
    const res = await fetch('/api/themes/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ themes: Array.isArray(data) ? data : data.themes }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Не удалось импортировать темы');
    }
    await loadThemes();
    renderThemeList();
    showToast('Темы импортированы', 'success');
  } catch (e) {
    showToast(e.message || 'Не удалось импортировать темы', 'error');
  } finally {
    input.value = '';
  }
}


async function renderBrowser() {
  const listEl = document.getElementById('folderBrowserList');
  const pathEl = document.getElementById('folderBrowserPath');
  const upBtn = document.getElementById('browserUp');
  try {
    const url = browsePath ? `/api/browse?path=${encodeURIComponent(browsePath)}` : '/api/browse';
    const res = await fetch(url);
    if (!res.ok) {
      const err = await res.json();
      showToast(err.detail || 'Не удалось открыть папку', 'error');
      browsePath = '';
      return renderBrowser();
    }
    const data = await res.json();
    browseList = data.subdirs || [];
    pathEl.textContent = data.path || 'Компьютер';
    upBtn.style.visibility = data.is_root ? 'hidden' : 'visible';
    listEl.innerHTML = browseList.length
      ? browseList.map((d, i) => `
        <div class="browser-item" onclick="browseInto(${i})">
          <span class="icon">${icon('folder')}</span>
          <span class="browser-item-name">${escapeHtml(d)}</span>
        </div>`).join('')
      : '<div class="settings-hint browser-empty">В этой папке нет подпапок</div>';
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

function browseInto(index) {
  const name = browseList[index];
  if (name === undefined) return;
  if (!browsePath) {
    browsePath = name;
  } else {
    const sep = browsePath.endsWith('\\') || browsePath.endsWith('/') ? '' : '\\';
    browsePath = browsePath + sep + name;
  }
  renderBrowser();
}

function browserUp() {
  if (!browsePath) return;
  const trimmed = browsePath.replace(/[\\/]+$/, '');
  if (/^[a-zA-Z]:$/.test(trimmed)) {
    browsePath = '';
  } else {
    const idx = Math.max(trimmed.lastIndexOf('\\'), trimmed.lastIndexOf('/'));
    browsePath = idx < 0 ? '' : trimmed.substring(0, idx + 1);
  }
  renderBrowser();
}

async function selectBrowsedFolder() {
  if (!browsePath) {
    showToast('Выберите папку', 'error');
    return;
  }
  if (await applyMusicPath(browsePath)) {
    showToast('Папка с музыкой: ' + browsePath);
    closeSettings();
  }
}

async function applyMusicPath(name) {
  try {
    const res = await fetch('/api/musicsync_path', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: name })
    });
    if (!res.ok) {
      const err = await res.json();
      showToast(err.detail || 'Не удалось применить папку', 'error');
      return false;
    }
    await loadLibrary();
    return true;
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
    return false;
  }
}

async function saveMusicFolder() {
  const v = document.getElementById('settingsPathInput').value.trim();
  if (!v) return;
  if (await applyMusicPath(v)) {
    showToast('Папка с музыкой: ' + v);
    closeSettings();
  }
}

function pickUploadFiles() {
  const input = document.getElementById('uploadInput');
  if (input) input.click();
}

async function uploadFiles(input) {
  const files = Array.from(input.files || []);
  input.value = '';
  if (!files.length) return;
  const total = files.length;
  showToast(`Загрузка файлов: 0 из ${total}...`);
  const fd = new FormData();
  files.forEach(f => fd.append('files', f));
  try {
    const res = await fetch('/api/upload', { method: 'POST', body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || 'Не удалось загрузить файлы');
    const ok = (data.saved || []).length;
    const errs = data.errors || [];
    if (errs.length) {
      showToast(`Загружено ${ok} из ${total}. Ошибки: ${errs.slice(0, 3).map(e => e.name || 'файл').join(', ')}`, 'error');
    } else {
      showToast(`Загружено файлов: ${ok}`, 'success');
    }
    await loadLibrary();
  } catch (e) {
    showToast('Ошибка загрузки: ' + e.message, 'error');
  }
}

// ===== AUDIO =====
const audio = new Audio();
audio.volume = state.volume;
audio.preload = 'auto';

// ===== INIT =====
document.addEventListener('DOMContentLoaded', async () => {
  let me = null;
  try {
    const r = await _origFetch('/api/auth/me');
    if (r.ok) me = await r.json();
  } catch (e) {}
  if (!me) {
    document.getElementById('loading').classList.add('hidden');
    showLogin();
    return;
  }
  MS_USER = me;
  applyRoleUI();
  const accName = document.getElementById('accountName');
  if (accName) accName.textContent = me.username;
  const accRole = document.getElementById('accountRole');
  if (accRole) accRole.textContent = me.role === 'admin' ? 'Администратор' : 'Пользователь';
  await loadThemes();
  let serverThemeId = 'dark';
  try {
    const res = await fetch('/api/themes/active');
    if (res.ok) {
      const data = await res.json();
      if (data && data.theme_id) serverThemeId = data.theme_id;
    }
  } catch (e) {}
  const themeToApply = getThemeById(serverThemeId) || BUILTIN_THEMES[0];
  applyTheme(themeToApply, false);
  initThemeEditorEvents();
  await loadLibrary();
  document.querySelectorAll('.sort-btn').forEach(b => b.classList.toggle('active', b.dataset.sort === libSort));
  loadUserPlaylists();
  const shuffleBtn = document.getElementById('shuffleBtn');
  if (shuffleBtn) shuffleBtn.classList.toggle('active', state.shuffle);
  const repeatBtn = document.getElementById('repeatBtn');
  if (repeatBtn) {
    repeatBtn.classList.toggle('active', state.repeat !== 'none');
    repeatBtn.innerHTML = icon(state.repeat === 'one' ? 'repeat_one' : 'repeat');
  }
  fetch('/api/musicsync_folder')
    .then(r => r.json())
    .then(d => {
      if (d && d.folder) {
        msMusicFolder = d.folder;
        document.getElementById('musicRootName').textContent = d.folder;
      }
    })
    .catch(() => {});
  initMediaSession();
  initEvents();
  document.getElementById('loading').classList.add('hidden');
});

async function loadLibrary(options = {}) {
  const { append = false, reset = false } = options;
  if (state.libraryLoading) return;
  if (reset) {
    state.libraryOffset = 0;
    state.libraryHasMore = true;
    state.tracks = [];
    state.currentList = [];
    libraryAllTracks = null;
  }

  state.libraryLoading = true;
  try {
    const url = new URL('/api/files', window.location.origin);
    url.searchParams.set('limit', String(state.libraryChunkSize));
    url.searchParams.set('offset', String(state.libraryOffset));
    url.searchParams.set('sort', libSort);
    const res = await fetch(url);
    const data = await res.json();

    const tracks = data.tracks || [];
    if (append) {
      state.tracks = state.tracks.concat(tracks);
    } else {
      state.tracks = tracks;
    }

    state.libraryTotal = Number(data.total || state.tracks.length);
    state.libraryHasMore = Boolean(data.has_more);
    state.libraryOffset += tracks.length;
    state.currentList = state.tracks.slice();
    buildLibIndex();
    syncStore();

    document.getElementById('statTracks').textContent = state.libraryTotal;
    if (append && libraryVList && state.currentView === 'library') {
      libraryVList.appendData(tracks);
    } else {
      renderLibrary();
    }
  } catch (e) {
    showToast('Ошибка загрузки: ' + e.message, 'error');
  } finally {
    state.libraryLoading = false;
  }
}

let libraryAllTracks = null;
let libraryAllSort = null;

async function ensureLibraryAll() {
  if (libraryAllTracks && libraryAllSort === libSort) return libraryAllTracks;
  const all = [];
  let offset = 0;
  const limit = 500;
  for (;;) {
    const url = new URL('/api/files', window.location.origin);
    url.searchParams.set('limit', String(limit));
    url.searchParams.set('offset', String(offset));
    url.searchParams.set('sort', libSort);
    const res = await fetch(url);
    const data = await res.json();
    const tracks = data.tracks || [];
    all.push(...tracks);
    if (!data.has_more || !tracks.length) break;
    offset += tracks.length;
  }
  libraryAllTracks = all;
  libraryAllSort = libSort;
  return all;
}

// ===== TRACK ITEM MARKUP =====
function trackItemHtml(t, num, onClick) {
  const playAttr = onClick ? `onclick="${onClick}"` : `data-play="${attr(t.path)}"`;
  return `
  <div class="track-item ${state.currentTrack && state.currentTrack.path === t.path ? 'active' : ''}" data-index="${num}" data-path="${attr(t.path)}" ${playAttr}>
    <span class="track-drag-handle" draggable="true" title="Перетащить в плейлист" onclick="event.stopPropagation()"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M9 5h2v2H9zM13 5h2v2h-2zM9 11h2v2H9zM13 11h2v2h-2zM9 17h2v2H9zM13 17h2v2h-2z"/></svg></span>
    <span class="track-num">${num + 1}</span>
    <div class="track-cover">${coverMarkup(t)}<div class="track-cover-state">${state.currentTrack && state.currentTrack.path === t.path ? (state.isPlaying ? icon('pause') : icon('play')) : ''}</div></div>
    <div class="track-info">
      <div class="track-title" data-path="${attr(t.path)}"
        onclick="event.stopPropagation();openNowPanel(this.dataset.path)"
        title="Открыть текст и информацию">${escapeHtml(t.title)}</div>
      <div class="track-artist artist-link" data-artist="${attr(t.artist || '')}" title="Открыть страницу исполнителя" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)">${escapeHtml(t.artist || 'Неизвестный')}</div>
    </div>
    <span class="track-album">${escapeHtml(t.album || '')}</span>
    <span class="track-duration">${formatTime(t.duration)}</span>
  </div>`;
}

function updateTrackCoverStates() {
  syncStore();
  if (libraryVList && state.currentView === 'library') {
    libraryVList.refresh();
    return;
  }
  if (searchVList && state.currentView === 'search') {
    searchVList.refresh();
    return;
  }
  if (playlistVList && state.currentView === 'playlist') {
    playlistVList.refresh();
    return;
  }
  const cur = state.currentTrack ? state.currentTrack.path : null;
  document.querySelectorAll('.track-item').forEach(el => {
    const stateEl = el.querySelector('.track-cover-state');
    if (!stateEl) return;
    const isCur = el.dataset.path === cur;
    if (isCur) {
      stateEl.innerHTML = state.isPlaying ? icon('pause') : icon('play');
      stateEl.classList.add('visible');
    } else {
      stateEl.innerHTML = '';
      stateEl.classList.remove('visible');
    }
  });
}

// ===== RENDERING =====
function sortByTitle(a, b) {
  return String(a.title || '').localeCompare(String(b.title || ''), 'ru');
}

function sortByNewest(a, b) {
  const ma = a.mtime_ns || (a.added_at || 0) * 1e9 || 0;
  const mb = b.mtime_ns || (b.added_at || 0) * 1e9 || 0;
  return mb - ma || sortByTitle(a, b);
}

function sortedLibraryList() {
  const list = [...state.tracks];
  if (libSort === 'added') {
    list.sort(sortByNewest);
  } else {
    list.sort(sortByTitle);
  }
  return list;
}

function renderLibrary() {
  const el = document.getElementById('libraryList');
  if (!el) return;

  if (!state.tracks.length) {
    if (libraryVList) { libraryVList.destroy(); libraryVList = null; }
    const hint = isAdmin()
      ? `Библиотека пуста. Поместите треки в папку «${msMusicFolder}» и нажмите «Пересканировать» в шапке.`
      : `Ваша библиотека пуста. Скачайте треки через «Найти» или попросите администратора добавить файлы в вашу папку.`;
    el.innerHTML = `<p style="color:var(--text-muted);padding:40px;text-align:center;">${hint}</p>`;
    state.currentList = [];
    libIndex = new Map();
    return;
  }

  state.currentList = state.tracks.slice();
  buildLibIndex();
  syncStore();
  const vlist = ensureLibraryVList();
  if (vlist) vlist.setData(state.currentList);
}

async function maybeLoadMoreLibrary() {
  if (state.currentView !== 'library' || state.libraryLoading || !state.libraryHasMore) return;
  const el = document.getElementById('libraryList');
  if (!el) return;
  const gap = el.scrollHeight - (el.scrollTop + el.clientHeight);
  if (gap > 220) return;
  await loadLibrary({ append: true });
}

async function maybeLoadMorePlaylist() {
  if (state.currentView !== 'playlist' || state.playlistLoading || !state.playlistHasMore) return;
  const el = document.getElementById('playlistList');
  if (!el) return;
  const gap = el.scrollHeight - (el.scrollTop + el.clientHeight);
  if (gap > 220) return;
  await loadPlaylistChunk(true);
}

(function () {
  const libEl = document.getElementById('libraryList');
  if (libEl) {
    libEl.addEventListener('scroll', () => {
      if (state.currentView !== 'library') return;
      maybeLoadMoreLibrary();
    });
  }
  const playlistEl = document.getElementById('playlistList');
  if (playlistEl) {
    playlistEl.addEventListener('scroll', () => {
      if (state.currentView !== 'playlist') return;
      maybeLoadMorePlaylist();
    });
  }
})();

function setLibrarySort(mode) {
  libSort = mode;
  try { localStorage.setItem('libSort', mode); } catch (e) {}
  document.querySelectorAll('.sort-btn').forEach(b => b.classList.toggle('active', b.dataset.sort === mode));
  if (state.currentView === 'library') loadLibrary({ reset: true });
}

function setPlaylistSort(mode) {
  plSort = mode;
  try { localStorage.setItem('plSort', mode); } catch (e) {}
  document.querySelectorAll('#view-playlist .sort-btn').forEach(b => b.classList.toggle('active', b.dataset.sort === mode));
  if (state.currentView === 'playlist' && currentPlaylistId) openPlaylistView(currentPlaylistId);
}

function renderPlaylistsGrid() {
  const el = document.getElementById('playlistsGrid');
  const list = [...userPlaylists];

  if (!list.length) {
    el.innerHTML = '<p style="color:var(--text-muted);grid-column:1/-1;padding:40px;text-align:center;">Плейлисты не найдены</p>';
    return;
  }

  el.innerHTML = list.slice(0, 100).map(p => `
    <div class="card" data-playlist-id="${p.id}" onclick="switchView('playlist', ${p.id})">
      <div class="card-cover">
        <img src="/api/playlist_cover/${p.id}" alt="" loading="lazy" onerror="this.style.display='none'">
        <span class="card-cover-fallback">${icon('queue')}</span>
        <div class="play-overlay"><div class="play-btn-circle">${icon('play')}</div></div>
      </div>
      <div class="card-title">${escapeHtml(p.name)}</div>
      <div class="card-subtitle">${p.track_count} треков</div>
    </div>
  `).join('');
}

function renderPlaylists() {
  const el = document.getElementById('playlistNav');
  if (!el) return;

  el.innerHTML = userPlaylists.slice(0, 40).map(p => `
    <div class="nav-item" data-playlist-id="${p.id}" data-view="playlist" data-name="${attr(p.name)}">
      <span class="icon">${icon('queue')}</span><span>${escapeHtml(p.name)}</span>
    </div>`).join('');
}

// ===== USER PLAYLISTS =====
let userPlaylists = [];
let currentPlaylistId = null;

async function loadUserPlaylists() {
  try {
    const res = await fetch('/api/playlists');
    const data = await res.json();
    userPlaylists = data.playlists || [];
    renderPlaylists();
    const stat = document.getElementById('statFolders');
    if (stat) stat.textContent = userPlaylists.length;
  } catch (e) {
    userPlaylists = [];
  }
}

async function createPlaylist() {
  const name = (prompt('Название нового плейлиста:') || '').trim();
  if (!name) return;
  try {
    const res = await fetch('/api/playlists', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    });
    if (!res.ok) {
      const err = await res.json();
      showToast(err.detail || 'Не удалось создать плейлист', 'error');
      return;
    }
    const p = await res.json();
    await loadUserPlaylists();
    showToast('Плейлист создан');
    switchView('playlist', p.id);
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

function deleteCurrentPlaylist() {
  if (!currentPlaylistId) return;
  const p = userPlaylists.find(x => x.id === currentPlaylistId);
  if (!p) return;
  pendingPlaylistDelete = p;
  openPlaylistDelete();
}

async function loadPlaylistChunk(append = false) {
  if (!currentPlaylistId || state.playlistLoading) return;
  if (!append) {
    state.playlistOffset = 0;
    state.playlistHasMore = true;
    state.currentList = [];
  }

  state.playlistLoading = true;
  try {
    const url = new URL('/api/playlists/' + currentPlaylistId, window.location.origin);
    url.searchParams.set('limit', String(state.playlistChunkSize));
    url.searchParams.set('offset', String(state.playlistOffset));
    url.searchParams.set('sort', plSort);
    const res = await fetch(url);
    if (!res.ok) throw new Error('Плейлист не найден');
    const data = await res.json();
    const tracks = data.tracks || [];
    if (append) {
      state.currentList = state.currentList.concat(tracks);
    } else {
      state.currentList = tracks.slice();
    }
    state.playlistTotal = Number(data.total || state.currentList.length);
    state.playlistHasMore = Boolean(data.has_more);
    state.playlistOffset += tracks.length;

    document.getElementById('playlistSubtitle').textContent = state.playlistTotal + ' треков';
    renderPlaylistList();
  } catch (e) {
    showToast('Ошибка загрузки плейлиста: ' + e.message, 'error');
  } finally {
    state.playlistLoading = false;
  }
}

async function openPlaylistView(id) {
  if (!id) return;
  currentPlaylistId = id;
  try {
    const res = await fetch('/api/playlists/' + id);
    if (!res.ok) throw new Error('Плейлист не найден');
    const data = await res.json();
    document.querySelectorAll('.nav-item').forEach(n => {
      n.classList.toggle('active', n.dataset.view === 'playlist' && n.dataset.playlistId === String(id));
    });
    document.getElementById('playlistTitle').innerHTML =
      icon('queue') + ' ' + escapeHtml(data.name);
    document.querySelectorAll('#view-playlist .sort-btn').forEach(b => b.classList.toggle('active', b.dataset.sort === plSort));

    const delBtn = document.getElementById('deletePlaylistBtn');
    if (delBtn) delBtn.style.display = '';

    state.playlistTotal = Number(data.total || 0);
    state.playlistOffset = 0;
    state.playlistHasMore = true;
    state.currentList = [];
    await loadPlaylistChunk(false);
  } catch (e) {
    showToast('Ошибка загрузки плейлиста: ' + e.message, 'error');
  }
}

// ===== VIRTUALIZED PLAYLIST LIST =====
let playlistVList = null;

function ensurePlaylistVList() {
  if (playlistVList) return playlistVList;
  const el = document.getElementById('playlistList');
  if (!el) return null;
  el.innerHTML = '';
  playlistVList = new VirtualList(el, {
    rowHeight: TRACK_ROW_HEIGHT,
    overscan: 10,
    createRow: makeTrackRowEl,
    renderRow: renderTrackRow,
  });
  return playlistVList;
}

function renderPlaylistList() {
  const el = document.getElementById('playlistList');
  if (!el) return;

  const tracks = state.currentList || [];
  if (!tracks.length) {
    if (playlistVList) { playlistVList.destroy(); playlistVList = null; }
    el.innerHTML = '<p style="color:var(--text-muted);padding:40px;text-align:center;">В плейлисте пока нет треков. Нажмите правой кнопкой на трек и выберите «Добавить в плейлист».</p>';
    return;
  }

  syncStore();
  const vlist = ensurePlaylistVList();
  if (vlist) vlist.setData(tracks);
  updateTrackCoverStates();
}

function renderPlaylistSubtitle() {
  const el = document.getElementById('playlistSubtitle');
  if (el) el.textContent = (state.currentList || []).length + ' треков';
}

async function rollbackPlaylistState(pid) {
  await loadUserPlaylists();
  if (state.currentView === 'playlist' && currentPlaylistId === pid) {
    await openPlaylistView(pid);
  }
}

async function addTrackToPlaylist(path, pid) {
  closeContextMenu();
  const track = state.tracks.find(t => t.path === path) || null;
  const isOpen = state.currentView === 'playlist' && currentPlaylistId === pid;
  const alreadyInOpen = isOpen && state.currentList.some(t => t.path === path);

  if (track && isOpen && !alreadyInOpen) {
    state.currentList.push(track);
    if (plSort === 'title') state.currentList.sort(sortByTitle);
    else if (plSort === 'new') state.currentList.sort(sortByNewest);
    renderPlaylistList();
    renderPlaylistSubtitle();
  }
  const pl = userPlaylists.find(p => p.id === pid);
  if (pl && !pl.is_folder) {
    pl.track_count = (pl.track_count || 0) + 1;
    renderPlaylists();
  }

  try {
    const res = await fetch(`/api/playlists/${pid}/tracks`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path })
    });
    if (!res.ok) {
      const err = await res.json();
      showToast(err.detail || 'Не удалось добавить трек', 'error');
      await rollbackPlaylistState(pid);
      return;
    }
    showToast('Добавлено в плейлист');
    await loadUserPlaylists();
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
    await rollbackPlaylistState(pid);
  }
}

async function removeFromCurrentPlaylist(path) {
  if (!currentPlaylistId) return;
  await removeTrackFromPlaylistByPath(path, currentPlaylistId);
}

// ===== DRAG & DROP: ДОБАВЛЕНИЕ ТРЕКОВ В ПЛЕЙЛИСТЫ =====
let dragTrackPath = null;
let dragOverTarget = null;
let dragImageEl = null;
let dragOverPending = null;
let dragOverFrame = 0;
let dragOverSource = null;

function isPlaylistDropTarget(el) {
  return !!el.closest('.nav-item[data-view="playlist"], .card[data-playlist-id], #view-playlist');
}

function playlistIdForTarget(el) {
  const nav = el.closest('.nav-item[data-view="playlist"]');
  if (nav && nav.dataset.playlistId) return parseInt(nav.dataset.playlistId, 10);
  const card = el.closest('.card[data-playlist-id]');
  if (card) return parseInt(card.dataset.playlistId, 10);
  if (el.closest('#view-playlist') && currentPlaylistId) return currentPlaylistId;
  return null;
}

function clearDragOver() {
  if (dragOverPending) {
    cancelAnimationFrame(dragOverFrame);
    dragOverPending = null;
  }
  if (dragOverTarget) {
    dragOverTarget.classList.remove('drag-over');
    dragOverTarget = null;
  }
}

function scheduleDragOver(target) {
  if (dragOverPending === target) return;
  dragOverPending = target;
  cancelAnimationFrame(dragOverFrame);
  dragOverFrame = requestAnimationFrame(() => {
    if (dragOverTarget !== target) {
      if (dragOverTarget) dragOverTarget.classList.remove('drag-over');
      dragOverTarget = target;
    }
    target.classList.add('drag-over');
    dragOverPending = null;
  });
}

document.addEventListener('dragstart', (e) => {
  const handle = e.target.closest('.track-drag-handle');
  if (!handle) return;
  const item = handle.closest('.track-item');
  if (!item || !item.dataset.path) return;
  document.body.classList.add('dragging');
  dragTrackPath = item.dataset.path;
  dragOverSource = null;
  const title = (item.querySelector('.track-title') && item.querySelector('.track-title').textContent) || '';
  dragImageEl = document.createElement('div');
  dragImageEl.className = 'drag-chip';
  dragImageEl.textContent = title;
  document.body.appendChild(dragImageEl);
  e.dataTransfer.setDragImage(dragImageEl, 12, 12);
  e.dataTransfer.setData('text/plain', item.dataset.path);
  e.dataTransfer.effectAllowed = 'copy';
  item.classList.add('dragging');
});

document.addEventListener('dragend', (e) => {
  const item = e.target.closest('.track-item');
  if (item) item.classList.remove('dragging');
  document.body.classList.remove('dragging');
  if (dragImageEl) {
    dragImageEl.remove();
    dragImageEl = null;
  }
  clearDragOver();
  dragTrackPath = null;
  dragOverSource = null;
});

document.addEventListener('dragover', (e) => {
  if (!dragTrackPath) return;
  // preventDefault на каждом событии отключает нативный автопрокрут браузера (главный источник
  // лага при драге по большой библиотеке); сама обработка — раз в N событий (см. ниже)
  e.preventDefault();
  const source = e.target instanceof Element ? e.target : null;
  if (!source) return;
  // mousemove даёт десятки dragover на одном и том же элементе: `closest` и обновление
  // подсветки делаем только при смене элемента под курсором
  if (source === dragOverSource) return;
  dragOverSource = source;
  const drop = isPlaylistDropTarget(source);
  if (!drop) {
    clearDragOver();
    return;
  }
  e.dataTransfer.dropEffect = 'copy';
  const target = source.closest('.nav-item[data-view="playlist"], .card[data-playlist-id], #view-playlist');
  if (target) scheduleDragOver(target);
});

document.addEventListener('dragleave', (e) => {
  if (!(e.target instanceof Element)) return;
  const target = e.target.closest('.drag-over');
  if (target && (!e.relatedTarget || !target.contains(e.relatedTarget))) clearDragOver();
});

document.addEventListener('drop', (e) => {
  e.preventDefault();
  clearDragOver();
  const path = dragTrackPath;
  dragTrackPath = null;
  document.body.classList.remove('dragging');
  dragOverSource = null;
  if (!path) return;
  const pid = playlistIdForTarget(e.target);
  if (!pid) return;
  addTrackToPlaylist(path, pid);
});

// ===== VIEW SWITCHING =====
function switchView(view, param) {
  if (view === 'selections' && !isAdmin()) {
    showToast('Только для администратора');
    return;
  }
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

  state.currentView = view;

  if (view === 'library') {
    document.getElementById('view-library').classList.add('active');
    document.querySelector('[data-view="library"]').classList.add('active');
    renderLibrary();
  } else if (view === 'search') {
    document.getElementById('view-search').classList.add('active');
    document.querySelector('[data-view="search"]').classList.add('active');
  } else if (view === 'playlists') {
    document.getElementById('view-playlists').classList.add('active');
    const nav = document.querySelector('[data-view="playlists"]');
    if (nav) nav.classList.add('active');
    renderPlaylistsGrid();
  } else if (view === 'playlist') {
    const pid = parseInt(param, 10);
    document.getElementById('view-playlist').classList.add('active');
    openPlaylistView(pid);
  } else if (view === 'artist') {
    document.getElementById('view-artist').classList.add('active');
    document.querySelector('[data-view="library"]').classList.add('active');
    openArtistView(param);
  } else if (view === 'web') {
    document.getElementById('view-web').classList.add('active');
    const nav = document.querySelector('[data-view="web"]');
    if (nav) nav.classList.add('active');
  } else if (view === 'dupes') {
    document.getElementById('view-dupes').classList.add('active');
    const nav = document.querySelector('[data-view="dupes"]');
    if (nav) nav.classList.add('active');
    loadDuplicates();
  } else if (view === 'selections') {
    document.getElementById('view-selections').classList.add('active');
    const nav = document.querySelector('[data-view="selections"]');
    if (nav) nav.classList.add('active');
    openSelections();
  }
}

// ===== ПОДБОРКИ =====
const selState = {
  days: [],
  activeDate: null,
  tab: 'tracks',
  loading: false
};
let selCache = { tracks: [], album: null, artist: null };
let selCacheByDate = {};

function fmtDate(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return y + '-' + m + '-' + dd;
}

function selVisibleDays(days) {
  const today = fmtDate(new Date());
  return (days || []).filter(d => d.date <= today);
}

function selStatusLabel(status) {
  return {
    pending: 'Ожидание',
    generating: 'Формируется…',
    ready: 'Готова',
    partial: 'Частично',
    failed: 'Ошибка'
  }[status] || status || '—';
}

function selShortStamp(iso) {
  if (!iso) return '';
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  if (!m) return String(iso);
  return m[3] + '.' + m[2] + ' ' + m[4] + ':' + m[5];
}

function selDayTitle(d) {
  const bits = [];
  if (d.tracks_count) bits.push(d.tracks_count + ' треков дня');
  if (d.has_album) bits.push('альбом дня');
  if (d.has_artist) bits.push('исполнитель дня');
  return bits.join(', ') || 'Подборка';
}

function selDateLabel(dateStr) {
  const d = new Date(dateStr + 'T00:00:00');
  const now = new Date(); now.setHours(0, 0, 0, 0);
  const diff = Math.round((now - d) / 86400000);
  const days = ['Вс', 'Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб'];
  if (diff === 0) return 'Сегодня';
  if (diff === 1) return 'Вчера';
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  return `${days[d.getDay()]}. ${dd}.${mm}`;
}

function selDotCls(status) {
  return {
    ready: 'sel-dot-ok', partial: 'sel-dot-part', failed: 'sel-dot-fail',
    generating: 'sel-dot-gen', pending: 'sel-dot-pend'
  }[status] || 'sel-dot-pend';
}

const SEL_MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
const SEL_DAYS = ['Воскресенье', 'Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота'];

function selLongDate(dateStr) {
  const d = new Date(dateStr + 'T00:00:00');
  return SEL_DAYS[d.getDay()] + ', ' + d.getDate() + ' ' + SEL_MONTHS[d.getMonth()];
}

function playSelAll() {
  if (state.currentTrack && state.currentTrack.isSel && !audio.paused) {
    togglePlay();
    return;
  }
  const playable = selCache.tracks.filter(x => x.playable);
  if (!playable.length) { showToast('Нет треков для прослушивания', 'error'); return; }
  playFromSelQueue(playable.map(selQueueTrack), 0);
}

async function openSelections() {
  if (selState.loading) return;
  selState.loading = true;
  selCacheByDate = {};
  try {
    const res = await fetch('/api/selections/days?limit=8');
    const data = await res.json();
    selState.days = selVisibleDays(data.days);

    const today = fmtDate(new Date());
    const todayDay = selState.days.find(d => d.date === today);

    if (!selState.activeDate || !selState.days.some(d => d.date === selState.activeDate)) {
      selState.activeDate = todayDay ? today : (selState.days.length ? selState.days[0].date : null);
    }
      renderSelDaysBar();
      await loadSelData();
    } catch (e) {
    } finally {
    selState.loading = false;
  }
}

function selTab(name) {
  selState.tab = name;
  document.querySelectorAll('.sel-tab').forEach(b =>
    b.classList.toggle('active', b.dataset.selTab === name));
  document.querySelectorAll('.sel-pane').forEach(p =>
    p.classList.toggle('active', p.id === 'sel' + name[0].toUpperCase() + name.slice(1) + 'Pane'));
  loadSelData();
}

function renderSelDaysBar() {
  const el = document.getElementById('selDaysBar');
  if (!el) return;
  const active = selState.activeDate;
  if (active) {
    selState.days = [...selState.days].sort((a, b) => {
      const aAct = a.date === active ? 1 : 0;
      const bAct = b.date === active ? 1 : 0;
      if (aAct !== bAct) return bAct - aAct;
      return b.date.localeCompare(a.date);
    });
  }
  el.innerHTML = selState.days.map(d => `
    <div class="sel-day ${d.date === selState.activeDate ? 'active' : ''}">
      <button class="sel-day-select" title="${attr(selDayTitle(d))}" onclick="selSelectDay('${d.date}')">
        <span class="sel-day-dot ${selDotCls(d.status)}"></span>
        <span class="sel-day-label">${selDateLabel(d.date)}</span>
      </button>
      <button class="sel-day-del" title="Удалить подборку за этот день" onclick="deleteSelDay('${d.date}')">${icon('close')}</button>
    </div>`).join('');
}

async function selSelectDay(date) {
  selState.activeDate = date;
  renderSelDaysBar();
  await loadSelData();
}

async function loadSelData(force) {
  const day = selState.days.find(d => d.date === selState.activeDate);
  if (!selState.activeDate) {
    selCache = { tracks: [], album: null, artist: null };
    renderSelTracks([]); renderSelAlbum(null); renderSelArtist(null);
    updateSelTabCounts([], null, null);
    return;
  }
  if (day && (day.status === 'pending' || day.status === 'generating')) {
    renderSelLoading('Формируется подборка… треки предзагружаются');
    updateSelTabCounts([], null, null);
    return;
  }
  const cacheOk = day && (day.status === 'ready' || day.status === 'partial') && !force && selCacheByDate[selState.activeDate];
  if (!cacheOk) {
    try {
      const [tracksRes, albumsRes, artistsRes] = await Promise.all([
        fetch('/api/selections/tracks/' + selState.activeDate),
        fetch('/api/selections/albums/' + selState.activeDate),
        fetch('/api/selections/artists/' + selState.activeDate),
      ]);
      const [tracks, albums, artists] = await Promise.all([
        tracksRes.json(), albumsRes.json(), artistsRes.json(),
      ]);
      selCacheByDate[selState.activeDate] = { tracks: tracks.tracks || [], album: albums.album, artist: artists.artist };
    } catch (e) {
      return;
    }
  }
  selCache = selCacheByDate[selState.activeDate];
  renderSelTracks(selCache.tracks);
  renderSelAlbum(selCache.album);
  renderSelArtist(selCache.artist);
  updateSelTabCounts(selCache.tracks, selCache.album, selCache.artist);
}

function updateSelTabCounts(tracks, album, artist) {
  const counts = {
    tracks: (tracks && tracks.length) || 0,
    albums: album ? 1 : 0,
    artists: artist ? 1 : 0,
  };
  Object.keys(counts).forEach(k => {
    const el = document.getElementById('selTabCount' + k[0].toUpperCase() + k.slice(1));
    if (el) {
      el.textContent = counts[k] ? String(counts[k]) : '';
      el.classList.toggle('hidden', !counts[k]);
    }
  });
}

function selTrackCover(t) {
  if (!t.cover_url) {
    return `<div class="sel-track-cover-fallback">${icon('music')}</div>`;
  }
  return `<img src="${attr(t.cover_url)}" alt="" loading="lazy" onerror="this.parentNode.innerHTML='<div class=&quot;sel-track-cover-fallback&quot;>${attr(icon('music'))}</div>'">`;
}

function renderSelLoading(msg) {
  const html = `<div class="sel-loading"><span class="sel-spinner"></span><div>${escapeHtml(msg || 'Загрузка…')}</div></div>`;
  ['selTracksPane', 'selAlbumsPane', 'selArtistsPane'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
  });
}

function selEmptyHtml(text) {
  const day = selState.days.find(d => d.date === selState.activeDate);
  const canRetry = day && (day.status === 'failed' || day.status === 'partial');
  const retry = canRetry
    ? `<button class="btn btn-primary" onclick="regenerateSelDay()">${icon('refresh')} Сгенерировать заново</button>`
    : '';
  return `<div class="sel-empty">${escapeHtml(text)}</div>${retry ? `<div class="sel-empty-actions">${retry}</div>` : ''}`;
}

async function regenerateSelDay() {
  const date = selState.activeDate;
  if (!date) return;
  try {
    await fetch('/api/selections/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ date: date })
    });
  } catch (e) {}
  const res = await fetch('/api/selections/days?limit=8');
  selState.days = selVisibleDays(((await res.json()).days || [])).sort((a, b) => b.date.localeCompare(a.date));
  delete selCacheByDate[date];
  renderSelDaysBar();
  await loadSelData(true);
}

function selQueueTrack(t) {
  return {
    path: 'sel:track:' + t.id,
    id: t.id,
    title: t.title || 'Без названия',
    artist: t.artist || 'Неизвестный исполнитель',
    duration: t.duration || 0,
    has_cover: false,
    isSel: true,
    selKind: 'track',
    has_local: !!t.has_local,
    source_url: t.source_url || ''
  };
}

function selMiniQueueTrack(kind, date, idx, t) {
  return {
    path: 'sel:' + kind + ':' + date + ':' + idx,
    selKind: kind,
    date: date,
    idx: idx,
    title: t.title || 'Без названия',
    artist: t.artist || 'Неизвестный исполнитель',
    duration: t.duration || 0,
    has_cover: false,
    isSel: true,
    local_path: t.local_path || '',
    source_url: t.source_url || ''
  };
}

function selQueueUrl(t) {
  if (t.selKind === 'track') {
    if (t.has_local) return '/api/selections/stream/track/' + t.id;
    if (t.source_url) return '/api/web/preview?url=' + encodeURIComponent(t.source_url);
    return null;
  }
  if (t.local_path) return '/api/selections/stream/' + t.selKind + '/' + encodeURIComponent(t.date) + '/' + t.idx;
  if (t.source_url) return '/api/web/preview?url=' + encodeURIComponent(t.source_url);
  return null;
}

function playFromSelQueue(queue, index) {
  if (!queue.length || index < 0) return;
  state.queue = queue;
  state.currentIndex = index;
  state.shuffleHistory = [];
  playCurrent();
}

function updateSelPlayButtons() {
  const cur = state.currentTrack;
  const playing = cur && cur.isSel && !audio.paused;
  document.querySelectorAll('.sel-hero-play').forEach(b => {
    if (b.disabled) return;
    const tag = b.dataset.sel;
    const active = playing && (tag === cur.selKind || (tag === 'day' && cur.selKind === 'track'));
    b.classList.toggle('playing', active);
    b.innerHTML = (active ? icon('pause') : icon('play')) + ' ' + (active ? 'Пауза' : (b.dataset.selLabel || 'Слушать'));
  });
}

function refreshSelTrackStates() {
  const cur = state.currentTrack ? state.currentTrack.path : null;
  document.querySelectorAll('.sel-track-row').forEach(el => {
    el.classList.toggle('active', el.dataset.path === cur);
  });
  document.querySelectorAll('.sel-mini-track').forEach(el => {
    el.classList.toggle('active', el.dataset.path === cur);
  });
}

function renderSelTracks(tracks) {
  const el = document.getElementById('selTracksPane');
  if (!el) return;
  if (!tracks.length) {
    el.innerHTML = selEmptyHtml('Подборка треков ещё не готова');
    return;
  }
  const rows = tracks.map((t, i) => {
    const discovery = t.is_discovery ? '<span class="sel-discovery">Открытие дня</span>' : '';
    const dlBtn = t.downloaded
      ? `<button class="sel-btn done" title="Уже в библиотеке" aria-label="Уже в библиотеке">${icon('check')}</button>`
      : (t.has_local
          ? `<button class="sel-btn" onclick="event.stopPropagation();downloadSelTrack(${t.id})" title="Скачать в библиотеку" aria-label="Скачать в библиотеку">${icon('download')}</button>`
          : `<button class="sel-btn off" disabled title="Не предзагружен" aria-label="Не предзагружен">${icon('download')}</button>`);
    const banBtn = `<button class="sel-btn danger" onclick="event.stopPropagation();blacklistSelTrack(${t.id})" title="Не рекомендовать" aria-label="Не рекомендовать">${icon('ban')}</button>`;
    return `
      <div class="track-item sel-track-row ${state.currentTrack && state.currentTrack.path === 'sel:track:' + t.id ? 'active' : ''}" data-path="sel:track:${t.id}" onclick="playSelTrack(${t.id})">
        <span class="track-num">${i + 1}</span>
        <div class="track-cover">${selTrackCover(t)}<div class="track-cover-state"></div></div>
        <div class="track-info">
          <div class="track-title">${escapeHtml(t.title)}${discovery}</div>
          <div class="track-artist">${escapeHtml(t.artist)}</div>
        </div>
        <div class="track-actions">${dlBtn}${banBtn}</div>
        <span class="track-duration">${formatTime(t.duration)}</span>
      </div>`;
  }).join('');
  el.innerHTML = `
    <div class="sel-list-head">
      <span class="track-num">#</span>
      <span class="sel-head-cover"></span>
      <span class="track-album">Название</span>
      <span class="track-actions"></span>
      <span class="track-duration">Время</span>
    </div>
    <div class="sel-track-list">${rows}</div>`;
  updateTrackCoverStates();
  refreshSelTrackStates();
}

function selMiniTrack(date, kind, idx, t, fallbackCover) {
  const path = 'sel:' + kind + ':' + date + ':' + idx;
  const curPath = state.currentTrack ? state.currentTrack.path : null;
  const dlBtn = t.local_path
    ? `<button class="sel-btn" onclick="event.stopPropagation();downloadSelAsset('${kind}', '${date}', ${idx})" title="Скачать в библиотеку" aria-label="Скачать в библиотеку">${icon('download')}</button>`
    : `<button class="sel-btn off" disabled title="Не предзагружен" aria-label="Не предзагружен">${icon('download')}</button>`;
  const banBtn = `<button class="sel-btn danger" onclick="event.stopPropagation();blacklistSelAsset('${kind}', '${date}', ${idx})" title="Не рекомендовать" aria-label="Не рекомендовать">${icon('ban')}</button>`;
  const coverSrc = t.cover_url || fallbackCover || '';
  const cover = coverSrc
    ? `<img src="${attr(coverSrc)}" alt="" loading="lazy" onerror="this.style.display='none'">`
    : `<div class="sel-track-cover-fallback">${icon('music')}</div>`;
  return `
    <div class="track-item sel-track-row ${curPath === path ? 'active' : ''}" data-path="${attr(path)}" onclick="playSelAsset('${kind}', '${date}', ${idx})">
      <span class="track-num">${idx + 1}</span>
      <div class="track-cover">${cover}<div class="track-cover-state"></div></div>
      <div class="track-info">
        <div class="track-title">${escapeHtml(t.title)}</div>
        <div class="track-artist">${escapeHtml(t.artist || '')}</div>
      </div>
      <div class="track-actions">${dlBtn}${banBtn}</div>
      <span class="track-duration">${formatTime(t.duration)}</span>
    </div>`;
}

function renderSelAlbum(album) {
  const el = document.getElementById('selAlbumsPane');
  if (!el) return;
  if (!album) {
    el.innerHTML = selEmptyHtml('Альбом дня ещё не готов');
    return;
  }
  el.innerHTML = `
    <div class="sel-hero-card">
      <div class="sel-hero-card-bg"></div>
      <div class="sel-hero-card-cover">${album.cover_url
        ? `<img src="${attr(album.cover_url)}" alt="" loading="lazy" onerror="this.style.display='none'">`
        : `<div class="sel-cover-fallback">${icon('sparkles')}</div>`}</div>
      <div class="sel-hero-card-info">
        <div class="sel-hero-card-kicker">Альбом дня</div>
        <div class="sel-hero-card-title">${escapeHtml(album.title)}</div>
        <div class="sel-hero-card-subrow">
          <div class="sel-hero-card-sub">${escapeHtml(album.artist)}</div>
          <button class="sel-hero-ban" onclick="blacklistSelAlbum('${album.date}')" title="Не рекомендовать альбом">${icon('ban')}<span class="sel-ban-text">${escapeHtml('Не рекомендовать')}</span></button>
        </div>
        <div class="sel-hero-card-meta">${album.year ? album.year + ' · ' : ''}${album.category ? escapeHtml(album.category) : ''}</div>
        ${album.description ? `<div class="sel-album-desc" title="${attr(album.description)}">${escapeHtml(album.description)}</div>` : ''}
      </div>
    </div>
    <div class="sel-section-title">Композиции альбома</div>
    <div class="sel-track-list">${(album.tracks || []).map((t, i) => selMiniTrack(album.date, 'album', i, t, album.cover_url)).join('')}</div>`;
  updateTrackCoverStates();
  refreshSelTrackStates();
}

function renderSelArtist(artist) {
  const el = document.getElementById('selArtistsPane');
  if (!el) return;
  if (!artist) {
    el.innerHTML = selEmptyHtml('Исполнитель дня ещё не готов');
    return;
  }
  const genres = (artist.genres || []).map(g => `<span class="sel-genre">${escapeHtml(g)}</span>`).join('');
  const metaBits = [];
  if (artist.country) metaBits.push('Страна: ' + escapeHtml(artist.country));
  if (genres) metaBits.push('Жанры: ' + genres);
  el.innerHTML = `
    <div class="sel-hero-card">
      <div class="sel-hero-card-bg"></div>
      <div class="sel-hero-card-cover round">${artist.image_url
        ? `<img src="${attr(artist.image_url)}" alt="" loading="lazy" onerror="this.style.display='none'">`
        : `<div class="sel-cover-fallback">${icon('sparkles')}</div>`}</div>
      <div class="sel-hero-card-info">
        <div class="sel-hero-card-kicker">Исполнитель дня</div>
        <div class="sel-hero-card-subrow sel-hero-title-row">
          <div class="sel-hero-card-title">${escapeHtml(artist.name)}</div>
          <button class="sel-hero-ban" onclick="blacklistSelArtist('${artist.date}')" title="Не рекомендовать исполнителя">${icon('ban')}<span class="sel-ban-text">${escapeHtml('Не рекомендовать')}</span></button>
        </div>
        <div class="sel-hero-card-meta">${artist.category ? escapeHtml(artist.category) : ''}</div>
        ${metaBits.length ? `<div class="sel-artist-meta">${metaBits.join(' · ')}</div>` : ''}
        ${artist.description ? `<div class="sel-album-desc" title="${attr(artist.description)}">${escapeHtml(artist.description)}</div>` : ''}
      </div>
    </div>
    <div class="sel-section-title">Значимые треки</div>
    <div class="sel-track-list">${(artist.tracks || []).map((t, i) => selMiniTrack(artist.date, 'artist', i, t)).join('')}</div>`;
  updateTrackCoverStates();
  refreshSelTrackStates();
}

function playSelAlbum(date) {
  const album = selCache.album;
  const tracks = (album && album.tracks) || [];
  const playable = [];
  tracks.forEach((t, i) => { if (t.local_path || t.source_url) playable.push({ t: t, i: i }); });
  if (!playable.length) { showToast('В альбоме нет доступных треков', 'error'); return; }
  if (state.currentTrack && state.currentTrack.isSel && state.currentTrack.selKind === 'album' && !audio.paused) {
    togglePlay();
    return;
  }
  playFromSelQueue(playable.map(x => selMiniQueueTrack('album', date, x.i, x.t)), 0);
}

function playSelArtist(date) {
  const artist = selCache.artist;
  const tracks = (artist && artist.tracks) || [];
  const playable = [];
  tracks.forEach((t, i) => { if (t.local_path || t.source_url) playable.push({ t: t, i: i }); });
  if (!playable.length) { showToast('Нет доступных треков', 'error'); return; }
  if (state.currentTrack && state.currentTrack.isSel && state.currentTrack.selKind === 'artist' && !audio.paused) {
    togglePlay();
    return;
  }
  playFromSelQueue(playable.map(x => selMiniQueueTrack('artist', date, x.i, x.t)), 0);
}

function playSelAudio(url, track) {
  if (state.currentTrack && track.path === state.currentTrack.path && audio.src) {
    togglePlay();
    return;
  }
  resetWebPreviewButtons();
  state.currentTrack = track;
  const sep = url.indexOf('?') >= 0 ? '&' : '?';
  audio.src = url + sep + 't=' + Date.now();
  audio.onerror = () => { audio.onerror = null; showToast('Не удалось воспроизвести трек', 'error'); };
  audio.play().catch(() => showToast('Не удалось воспроизвести трек', 'error'));
  state.isPlaying = true;
  updatePlayIcons();
  updatePlayerUI();
  updatePlayerCover(track);
  updateMediaSession();
  updateCoverState();
  updateTrackCoverStates();
  refreshSelTrackStates();
  document.getElementById('currentTime').textContent = '0:00';
  document.getElementById('totalTime').textContent = formatTime(track.duration);
}

function playSelTrack(id) {
  const t = selCache.tracks.find(x => x.id === id);
  if (!t) return;
  if (state.currentTrack && state.currentTrack.path === 'sel:track:' + id && audio.src) {
    togglePlay();
    return;
  }
  const playable = selCache.tracks.filter(x => x.playable);
  if (!playable.length) { showToast('Нет треков для прослушивания', 'error'); return; }
  const queue = playable.map(selQueueTrack);
  const qi = queue.findIndex(q => q.id === id);
  playFromSelQueue(queue, qi >= 0 ? qi : 0);
}

function playSelAsset(kind, date, idx) {
  const src = kind === 'album' ? selCache.album : selCache.artist;
  const tracks = (src && src.tracks) || [];
  if (!tracks[idx]) return;
  if (state.currentTrack && state.currentTrack.path === 'sel:' + kind + ':' + date + ':' + idx && audio.src) {
    togglePlay();
    return;
  }
  const playable = [];
  tracks.forEach((t, i) => { if (t.local_path || t.source_url) playable.push({ t: t, i: i }); });
  if (!playable.length) { showToast('Трек недоступен для прослушивания', 'error'); return; }
  const queue = playable.map(x => selMiniQueueTrack(kind, date, x.i, x.t));
  const qi = queue.findIndex(q => q.idx === idx);
  playFromSelQueue(queue, qi >= 0 ? qi : 0);
}

async function downloadSelTrack(id) {
  try {
    const res = await fetch('/api/selections/track/' + id + '/download', { method: 'POST' });
    if (!res.ok) {
      const e = await res.json();
      showToast(e.detail || 'Ошибка', 'error');
      return;
    }
    showToast('Перенос трека в библиотеку…');
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
    return;
  }
  await loadSelData(true);
}

async function deleteSelDay(date) {
  if (!confirm(`Удалить подборку за ${selLongDate(date)}? Все файлы из папки дня будут удалены.`)) return;
  try {
    const res = await fetch('/api/selections/days/' + date, { method: 'DELETE' });
    if (!res.ok) {
      const e = await res.json();
      showToast(e.detail || 'Ошибка', 'error');
      return;
    }
    showToast('Подборка удалена');
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
    return;
  }
  if (date === selState.activeDate) {
    selState.activeDate = null;
    await openSelections();
  } else {
    const res = await fetch('/api/selections/days?limit=8');
    selState.days = selVisibleDays(((await res.json()).days || [])).sort((a, b) => b.date.localeCompare(a.date));
    renderSelDaysBar();
  }
  renderSelStatusPanel();
}

async function blacklistSelTrack(id) {
  try {
    await fetch('/api/selections/track/' + id + '/blacklist', { method: 'POST' });
    showToast('Трек добавлен в чёрный список');
  } catch (e) {}
  await loadSelData(true);
}

async function blacklistSelAlbum(date) {
  try {
    await fetch('/api/selections/album/' + date + '/blacklist', { method: 'POST' });
    showToast('Альбом добавлен в чёрный список');
  } catch (e) {}
  await loadSelData(true);
}

async function blacklistSelArtist(date) {
  try {
    await fetch('/api/selections/artist/' + date + '/blacklist', { method: 'POST' });
    showToast('Исполнитель добавлен в чёрный список');
  } catch (e) {}
  await loadSelData(true);
}

async function regenerateSelDayFor(date) {
  if (!date) return;
  try {
    const res = await fetch('/api/selections/replace', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ date })
    });
    const data = await res.json();
    if (data.status === 'busy' || data.status === 'running') {
      showToast('Уже выполняется генерация', 'error');
    } else {
      showToast('Подборка удалена, генерируется новая…');
    }
  } catch (e) {}
  renderSelStatusPanel();
  openSelections();
}

async function downloadSelAsset(kind, date, idx) {
  try {
    const res = await fetch('/api/selections/asset/' + kind + '/' + date + '/' + idx + '/download', { method: 'POST' });
    if (!res.ok) {
      const e = await res.json();
      showToast(e.detail || 'Ошибка', 'error');
      return;
    }
    showToast('Перенос трека в библиотеку…');
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
    return;
  }
  await loadSelData(true);
}

async function blacklistSelAsset(kind, date, idx) {
  try {
    await fetch('/api/selections/asset/' + kind + '/' + date + '/' + idx + '/blacklist', { method: 'POST' });
    showToast('Трек добавлен в чёрный список');
  } catch (e) {}
  await loadSelData(true);
}

// ===== ПОДБОРКИ: НАСТРОЙКИ =====
async function renderSelStatusPanel() {
  const el = document.getElementById('selStatusPanel');
  if (!el) return;
  try {
    const res = await fetch('/api/selections/status');
    const data = await res.json();
    const dayRows = (data.days || []).map(d => `
      <div class="sel-st-row">
        <span class="sel-day-dot ${selDotCls(d.status)}"></span>
        <span class="sel-st-date">${selDateLabel(d.date)}</span>
        <span class="sel-st-status">${selStatusLabel(d.status)}</span>
        <span class="sel-st-actions">
          <button class="sel-btn" title="Перегенерировать подборку за ${selLongDate(d.date)}" onclick="regenerateSelDayFor('${d.date}')">${icon('refresh')}</button>
          <button class="sel-btn danger" title="Удалить подборку за ${selLongDate(d.date)}" onclick="deleteSelDay('${d.date}')">${icon('trash')}</button>
        </span>
      </div>`).join('');
    el.innerHTML = `
      <div class="settings-section">
        <div class="settings-label">Папка подборок</div>
        <div class="settings-path">${escapeHtml(data.staging_dir || '')}</div>
      </div>
      <div class="settings-section">
        <div class="settings-label">Дни</div>
        <div class="settings-hint">Ежедневные подборки: треки дня, альбом и исполнитель.</div>
        <div class="sel-st-active" id="selStActive">${(data.active || []).length ? 'Формируются: ' + data.active.join(', ') : 'Простой'}</div>
        <div class="sel-st-days">${dayRows || '<div class="sel-bl-none">Дней пока нет</div>'}</div>
      </div>
      <div class="settings-section">
        <div class="settings-label">Чёрный список</div>
        <div class="settings-hint">Треки и исполнители из списка не попадают в подборки.</div>
        <div class="sel-bl" id="selBlacklist"></div>
      </div>`;
    renderSelBlacklist();
  } catch (e) {
    el.innerHTML = '';
  }
}

async function renderSelBlacklist() {
  const el = document.getElementById('selBlacklist');
  if (!el) return;
  try {
    const res = await fetch('/api/selections/blacklist');
    const data = await res.json();
    const artists = (data.artists || []).map(a =>
      `<span class="sel-bl-chip">${escapeHtml(a.name)}<button onclick="removeBlArtist('${attr(a.artist_key)}')">×</button></span>`).join('');
    const tracks = (data.tracks || []).map(t =>
      `<span class="sel-bl-chip">${escapeHtml(t.title)} — ${escapeHtml(t.artist)}<button onclick="removeBlTrack('${attr(t.track_key)}')">×</button></span>`).join('');
    el.innerHTML = `
      <div class="sel-bl-row"><span class="sel-bl-label">Исполнители</span><div class="sel-bl-chips">${artists || '<span class="sel-bl-none">пусто</span>'}</div></div>
      <div class="sel-bl-row"><span class="sel-bl-label">Треки</span><div class="sel-bl-chips">${tracks || '<span class="sel-bl-none">пусто</span>'}</div></div>`;
  } catch (e) {
  }
}

function updateSelStatusProgress(msg) {
  const el = document.getElementById('selStActive');
  if (!el) return;
  el.textContent = `${msg.day || ''} · ${msg.message || msg.stage || ''} (${msg.done || 0}/${msg.total || 0})`;
}

async function removeBlArtist(key) {
  await fetch('/api/selections/blacklist/artist/' + encodeURIComponent(key), { method: 'DELETE' });
  renderSelBlacklist();
  openSelections();
}

async function removeBlTrack(key) {
  await fetch('/api/selections/blacklist/track/' + encodeURIComponent(key), { method: 'DELETE' });
  renderSelBlacklist();
  openSelections();
}

// ===== SEARCH =====
let searchTimeout;
let searchResults = [];
function updateSearchClear() {
  const box = document.querySelector('.search-box');
  const input = document.getElementById('searchInput');
  if (box) box.classList.toggle('has-text', !!(input && input.value.trim()));
}

function clearSearch() {
  const input = document.getElementById('searchInput');
  if (input) input.value = '';
  handleSearch('');
  updateSearchClear();
  if (input) input.focus();
}

function handleSearch(query) {
  clearTimeout(searchTimeout);
  updateSearchClear();
  if (!query.trim()) {
    switchView('library');
    return;
  }

  searchTimeout = setTimeout(async () => {
    try {
      const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
      const data = await res.json();

      document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
      document.getElementById('view-search').classList.add('active');
      state.currentView = 'search';
      document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.view === 'search'));

      const el = document.getElementById('searchResults');
      const noHits = !(data.total_tracks || (data.artists && data.artists.length) || (data.albums && data.albums.length));
      if (noHits) {
        if (searchVList) { searchVList.destroy(); searchVList = null; }
        el.innerHTML = '<p style="color:var(--text-muted);padding:40px;text-align:center;">Ничего не найдено</p>';
        return;
      }

      const terms = query.trim().split(/\s+/).filter(t => t.length >= 2);
      searchResults = data.results || [];
      const vlist = ensureSearchVList();
      if (vlist) vlist.setData(buildSearchItems(data, terms));
    } catch (e) {}
  }, 300);
}

function buildSearchItems(data, terms) {
  const items = [];
  if (data.artists && data.artists.length) {
    items.push({ type: 'header', label: 'Исполнители' });
    data.artists.forEach(a => items.push({ type: 'artist', name: a.name, tracks: a.tracks, terms }));
  }
  if (data.albums && data.albums.length) {
    items.push({ type: 'header', label: 'Альбомы' });
    data.albums.forEach(a => items.push({ type: 'album', artist: a.artist, album: a.album, tracks: a.tracks, cover: a.cover, terms }));
  }
  if (data.results && data.results.length) {
    items.push({ type: 'header', label: 'Треки' + (data.total_tracks ? ' · ' + data.total_tracks : '') });
    data.results.forEach((t, i) => items.push({ type: 'track', track: t, index: i, terms }));
  }
  return items;
}

function playSearchResult(li) {
  const tracks = searchResults || [];
  if (!tracks[li]) return;
  playFromTracks(tracks, li);
}

function escapeRegExp(s) {
  return (s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function hlEscape(str, terms) {
  const s = escapeHtml(str || '');
  if (!terms || !terms.length || !s) return s;
  const re = new RegExp('(' + terms.map(t => escapeRegExp(escapeHtml(t))).join('|') + ')', 'gi');
  return s.replace(re, '<mark class="hl">$1</mark>');
}

// ===== VIRTUALIZED SEARCH LIST =====
let searchVList = null;

function ensureSearchVList() {
  if (searchVList) return searchVList;
  const el = document.getElementById('searchResults');
  if (!el) return null;
  el.innerHTML = '';
  searchVList = new VirtualList(el, {
    rowHeight: TRACK_ROW_HEIGHT,
    overscan: 10,
    createRow: makeSearchRowEl,
    renderRow: renderSearchRow,
  });
  return searchVList;
}

function makeSearchRowEl() {
  const d = document.createElement('div');
  d.className = 'vrow';
  return d;
}

function renderSearchRow(el, item, i) {
  if (item.type === 'header') {
    el.className = 'vrow vrow-header';
    el.dataset.path = '';
    el.removeAttribute('onclick');
    el.innerHTML = `<div class="search-section-header"><span class="search-section-label">${escapeHtml(item.label)}</span></div>`;
    return;
  }
  if (item.type === 'artist') {
    el.className = 'vrow vrow-artist artist-link search-artist-row';
    el.dataset.path = '';
    el.dataset.artist = item.name || '';
    el.removeAttribute('data-album');
    el.removeAttribute('onclick');
    el.innerHTML = `
      <div class="vrow-avatar">${escapeHtml((item.name || '?').trim().charAt(0).toUpperCase())}</div>
      <div class="vrow-artist-info">
        <div class="vrow-artist-name">${hlEscape(item.name, item.terms)}</div>
        <div class="vrow-artist-sub">Исполнитель</div>
      </div>
      <span class="vrow-artist-count">${item.tracks} тр.</span>`;
    return;
  }
  if (item.type === 'album') {
    el.className = 'vrow vrow-album search-album-row';
    el.dataset.path = '';
    el.dataset.artist = item.artist || '';
    el.dataset.album = item.album || '';
    el.removeAttribute('onclick');
    el.innerHTML = `
      <div class="vrow-album-cover">${item.cover
        ? `<img src="/api/cover/${encodeURIComponent(item.cover)}?size=thumb" alt="" loading="lazy" onerror="this.parentElement.innerHTML='&#127911;'">`
        : '&#127911;'}</div>
      <div class="vrow-album-info">
        <div class="vrow-album-name">${hlEscape(item.album, item.terms)}</div>
        <div class="vrow-album-artist">${hlEscape(item.artist, item.terms)}</div>
      </div>
      <span class="vrow-album-count">${item.tracks} тр.</span>`;
    return;
  }
  const t = item.track;
  const isCur = t.path === store.currentPath;
  el.className = 'vrow track-item' + (isCur ? ' active' : '');
  el.dataset.index = item.index;
  el.dataset.path = t.path;
  el.setAttribute('onclick', `playSearchResult(${item.index})`);
  el.innerHTML = searchTrackRowHtml(t, item.index, isCur, item.terms);
}

function searchTrackRowHtml(t, num, isCur, terms) {
  const title = hlEscape(t.title, terms);
  const artist = hlEscape(t.artist || 'Неизвестный', terms);
  const album = hlEscape(t.album || '', terms);
  const lyricBadge = t.lyrics_match
    ? '<span class="search-lyric-badge" title="Совпадение в тексте песни">текст</span>'
    : '';
  const stateIcon = isCur ? (store.playing ? icon('pause') : icon('play')) : '';
  return `
  <span class="track-drag-handle" draggable="true" title="Перетащить в плейлист" onclick="event.stopPropagation()"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M9 5h2v2H9zM13 5h2v2h-2zM9 11h2v2H9zM13 11h2v2h-2zM9 17h2v2H9zM13 17h2v2h-2z"/></svg></span>
  <span class="track-num">${num + 1}</span>
  <div class="track-cover">${coverMarkup(t)}<div class="track-cover-state${isCur ? ' visible' : ''}">${stateIcon}</div></div>
  <div class="track-info">
    <div class="track-title" data-path="${attr(t.path)}"
      onclick="event.stopPropagation();openNowPanel(this.dataset.path)"
      title="Открыть текст и информацию">${title} ${lyricBadge}</div>
    <div class="track-artist artist-link" data-artist="${attr(t.artist || '')}" title="Открыть страницу исполнителя" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)">${artist}</div>
  </div>
  <span class="track-album">${album}</span>
  <span class="track-duration">${formatTime(t.duration)}</span>`;
}

function openSearchAlbum(artist, album) {
  openArtistPage(artist, album);
}

// ===== PLAYER =====
function playFromTracks(tracks, index, opts) {
  if (!tracks || index < 0 || index >= tracks.length) return;
  const track = tracks[index];
  if (state.currentTrack && track.path === state.currentTrack.path && audio.src) {
    togglePlay();
    return;
  }
  state.queue = [...tracks];
  state.currentIndex = index;
  state.shuffleHistory = [];
  playCurrent(opts);
}

function playFromList(index) {
  playFromTracks(state.tracks, index);
}

function playTrack(track, opts) {
  if (pendingMovePath && track.path !== pendingMovePath) {
    const p = pendingMovePath;
    pendingMovePath = null;
    moveTrackNow(p);
  }
  state.currentTrack = track;
  const url = '/api/stream/' + encodeURIComponent(track.path);
  audio.src = url;
  audio.play().catch(() => {});

  resetWebPreviewButtons();

  updatePlayerUI();
  updatePlayerCover(track);
  state.isPlaying = true;
  updatePlayIcons();
  updateMediaSession();
  updateCoverState();

  if (opts && opts.keepPanel) {
    updatePanelHighlights();
    return;
  }
  const panel = document.getElementById('nowPanel');
  if (!panel.classList.contains('closed')) {
    openNowPanel(track.path, { forceOpen: false });
  }
}

function playCurrent(opts) {
  if (!state.queue.length) return;
  const track = state.queue[state.currentIndex];
  if (track && track.isSel) {
    const url = selQueueUrl(track);
    if (!url) { showToast('Трек недоступен для прослушивания', 'error'); return; }
    playSelAudio(url, track);
    return;
  }
  playTrack(track, opts);
}

function updatePanelHighlights() {
  const cur = state.currentTrack ? state.currentTrack.path : null;
  document.querySelectorAll('#tab-album .mini-track').forEach(el => {
    el.classList.toggle('active', el.dataset.play === cur);
  });
  document.querySelectorAll('#tab-artist .mini-track').forEach(el => {
    el.classList.toggle('active', el.dataset.play === cur);
  });
  document.querySelectorAll('#tab-recs .rec-card').forEach(el => {
    el.classList.toggle('active', el.dataset.play === cur);
  });
}

function updatePlayerUI() {
  if (!state.currentTrack) return;
  const t = state.currentTrack;

  document.getElementById('playerTitle').textContent = t.title || t.filename;
  const pa = document.getElementById('playerArtist');
  pa.classList.toggle('artist-link', !!t.artist);
  if (t.artist) pa.dataset.artist = t.artist; else delete pa.dataset.artist;
  pa.title = t.artist ? 'Открыть страницу исполнителя' : '';
  pa.textContent = t.artist || 'Неизвестный исполнитель';

  document.querySelectorAll('.track-item').forEach(el => {
    el.classList.toggle('active', el.dataset.path === t.path);
  });
  if (libraryVList && state.currentView === 'library') {
    syncStore();
    libraryVList.refresh();
  } else if (searchVList && state.currentView === 'search') {
    syncStore();
    searchVList.refresh();
  } else if (playlistVList && state.currentView === 'playlist') {
    syncStore();
    playlistVList.refresh();
  }
}

function updatePlayerCover(t) {
  const el = document.getElementById('playerCover');
  el.innerHTML = `
    ${coverMarkup(t)}
    <div class="cover-state" id="coverState">${state.isPlaying ? icon('pause') : icon('play')}</div>`;
}

function updateCoverState() {
  const el = document.getElementById('coverState');
  if (el) el.innerHTML = state.isPlaying ? icon('pause') : icon('play');
  updateTrackCoverStates();
  updateDupesPreviewButtons();
}

function updatePlayIcons() {
  const ic = state.isPlaying ? icon('pause') : icon('play');
  const main = document.getElementById('playBtn');
  if (main) main.innerHTML = ic;
  const lm = document.getElementById('lmPlayBtn');
  if (lm) lm.innerHTML = ic;
  updateSelPlayButtons();
}

function togglePlay() {
  if (!state.currentTrack && state.queue.length) {
    state.currentIndex = 0;
    playCurrent();
    return;
  }

  if (audio.paused) {
    if (state.currentTrack && state.currentTrack.isWeb) {
      refreshWebSrc();
      state.isPlaying = true;
      updatePlayIcons();
      updateWebPreviewButtons();
      updateMediaSession();
      updateCoverState();
      return;
    }
    audio.play().catch(() => {});
    state.isPlaying = true;
    updatePlayIcons();
  } else {
    audio.pause();
    state.isPlaying = false;
    updatePlayIcons();
  }
  updateMediaSession();
  updateCoverState();
  if (state.currentTrack && state.currentTrack.isWeb) updateWebPreviewButtons();
}

function playNext() {
  if (!state.queue.length) return;

  if (state.repeat === 'one') {
    audio.currentTime = 0;
    audio.play();
    return;
  }

  if (state.shuffle) {
    const n = state.queue.length;
    if (n <= 1) {
      playCurrent();
      return;
    }
    const played = state.shuffleHistory;
    let pool = [];
    for (let i = 0; i < n; i++) {
      if (i !== state.currentIndex && !played.includes(i)) pool.push(i);
    }
    if (!pool.length) {
      if (state.repeat === 'none') {
        audio.pause();
        state.isPlaying = false;
        state.shuffleHistory = [];
        updatePlayIcons();
        updateMediaSession();
        updateCoverState();
        return;
      }
      played.length = 0;
      for (let i = 0; i < n; i++) {
        if (i !== state.currentIndex) pool.push(i);
      }
    }
    if (!pool.length) {
      playCurrent();
      return;
    }
    state.currentIndex = pool[Math.floor(Math.random() * pool.length)];
    played.push(state.currentIndex);
    playCurrent();
    return;
  } else {
    state.currentIndex = (state.currentIndex + 1) % state.queue.length;
  }

  if (state.currentIndex === 0 && state.repeat === 'none') {
    audio.pause();
    state.isPlaying = false;
    updatePlayIcons();
    updateMediaSession();
    updateCoverState();
    return;
  }

  playCurrent();
}

function playPrev() {
  if (!state.queue.length) return;
  if (audio.currentTime > 3) {
    audio.currentTime = 0;
    return;
  }

  state.currentIndex = (state.currentIndex - 1 + state.queue.length) % state.queue.length;
  playCurrent();
}

function toggleShuffle() {
  state.shuffle = !state.shuffle;
  if (state.shuffle) state.shuffleHistory = [];
  localStorage.setItem('shuffleMode', state.shuffle ? '1' : '0');
  document.getElementById('shuffleBtn').classList.toggle('active', state.shuffle);
  showToast(state.shuffle ? 'Перемешивание включено' : 'Перемешивание выключено');
}

function toggleRepeat() {
  const modes = ['none', 'all', 'one'];
  const idx = (modes.indexOf(state.repeat) + 1) % modes.length;
  state.repeat = modes[idx];
  localStorage.setItem('repeatMode', state.repeat);

  const btn = document.getElementById('repeatBtn');
  btn.classList.toggle('active', state.repeat !== 'none');

  const labels = { none: 'Повтор выключен', all: 'Повтор списка', one: 'Повтор трека' };
  btn.innerHTML = icon(state.repeat === 'one' ? 'repeat_one' : 'repeat');

  showToast(labels[state.repeat]);
}

function setVolume(val) {
  state.volume = val / 100;
  audio.volume = state.volume;
  state.muted = false;
  updateVolumeIcon();
}

function toggleMute() {
  state.muted = !state.muted;
  if (state.muted) {
    state.prevVolume = state.volume;
    audio.volume = 0;
  } else {
    audio.volume = state.prevVolume;
  }
  updateVolumeIcon();
}

function updateVolumeIcon() {
  const v = state.muted ? 0 : state.volume;
  const iconEl = document.getElementById('volumeIcon');
  iconEl.innerHTML = v === 0 ? icon('volume_mute') : v < 0.5 ? icon('volume_mid') : icon('volume_high');
}

function seekTo(e) {
  if (!audio.duration) return;
  const rect = e.currentTarget.getBoundingClientRect();
  const pct = (e.clientX - rect.left) / rect.width;
  audio.currentTime = pct * audio.duration;
}

// ===== NOW PANEL =====
let nowTrack = null;
let nowLyrics = null;
let nowTab = 'lyrics';
let nowRequestId = 0;
let nowAlbumTracks = [];
let nowRecs = [];
let nowArtistTracks = [];

function toggleNowPanel() {
  const panel = document.getElementById('nowPanel');
  const closed = panel.classList.toggle('closed');
  if (!closed) {
    if (state.currentTrack) {
      openNowPanel(state.currentTrack.path);
    } else if (!nowTrack && state.tracks.length) {
      openNowPanel(state.tracks[0].path);
    }
  }
}

async function openNowPanel(path, opts) {
  if (!path) return;
  const forceOpen = !opts || opts.forceOpen !== false;
  const panel = document.getElementById('nowPanel');
  if (forceOpen && panel.classList.contains('closed')) panel.classList.remove('closed');
  const reqId = ++nowRequestId;

  try {
    const [infoRes, lyricsRes] = await Promise.all([
      fetch(`/api/track/${encodeURIComponent(path)}/info`),
      fetch(`/api/track/${encodeURIComponent(path)}/lyrics`)
    ]);
    if (reqId !== nowRequestId) return;
    if (!infoRes.ok) {
      showToast('Не удалось загрузить информацию о треке', 'error');
      return;
    }
    const info = await infoRes.json();
    nowTrack = info.track;

    document.getElementById('nowPanelTitle').textContent = nowTrack.title || nowTrack.filename;
    const na = document.getElementById('nowPanelArtist');
    na.classList.toggle('artist-link', !!nowTrack.artist);
    if (nowTrack.artist) na.dataset.artist = nowTrack.artist; else delete na.dataset.artist;
    na.title = nowTrack.artist ? 'Открыть страницу исполнителя' : '';
    na.textContent = nowTrack.artist || 'Неизвестный исполнитель';
    document.getElementById('nowPanelCover').innerHTML = coverMarkup(nowTrack);

    try {
      nowLyrics = await lyricsRes.json();
    } catch (e) {
      nowLyrics = null;
    }
    renderLyrics();
    renderAlbumTab(info);
    renderArtistTab(info);
    renderRecsTab(info);
    renderMetaTab(info.track);
    if (!document.querySelector(`.now-tab-btn[data-tab="${nowTab}"]`).classList.contains('active')) {
      switchNowTab(nowTab);
    }
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

function switchNowTab(tab) {
  nowTab = tab;
  document.querySelectorAll('.now-tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('.now-tab').forEach(t => t.classList.toggle('active', t.id === 'tab-' + tab));
  if (tab === 'lyrics') {
    lyricsScrollLockUntil = 0;
    updateLyricsHighlight();
  }
}

function renderLyrics() {
  const el = document.getElementById('lyricsText');
  lastLyricIdx = -1;
  cancelLyricsScroll();
  if (!nowLyrics || (nowLyrics.text === null && !nowLyrics.lines)) {
    el.classList.add('lyrics-empty');
    el.innerHTML = '<div class="lyrics-empty">Текст песни не найден</div>';
    updateLyricsButtons(false);
    return;
  }
  el.classList.remove('lyrics-empty');
  if (nowLyrics.synced && nowLyrics.lines && nowLyrics.lines.length) {
    el.innerHTML =
      '<div class="lyrics-title">Синхронизированный текст · караоке</div>' +
      nowLyrics.lines.map((l, i) =>
        `<div class="lyrics-line" data-i="${i}" data-time="${l.time}" onclick="seekLyricLine(${l.time})">${escapeHtml(l.text) || '&nbsp;'}</div>`
      ).join('');
    updateLyricsHighlight();
  } else {
    el.innerHTML = `<div class="lyrics-plain">${escapeHtml(nowLyrics.text || '')}</div>`;
  }
  updateLyricsButtons(true);
}

// ===== LYRICS: ХЕЛПЕРЫ (LRC) =====
function lrcTimeFmt(t) {
  t = Math.max(0, t);
  const m = Math.floor(t / 60);
  const s = Math.floor(t % 60);
  let cs = Math.round((t - Math.floor(t)) * 100);
  if (cs >= 100) cs = 99;
  return (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s + '.' + (cs < 10 ? '0' : '') + cs;
}

function lrcLinesToText(lines) {
  return (lines || []).map(l => `[${lrcTimeFmt(l.time)}]${l.text || ''}`).join('\n');
}

function parseLrcText(text) {
  const out = [];
  for (const raw of String(text || '').split('\n')) {
    const line = raw.replace(/^\s+|\s+$/g, '');
    if (!line) continue;
    const re = /\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]/g;
    const matches = [];
    let m;
    while ((m = re.exec(line)) !== null) matches.push(m);
    if (!matches.length) continue;
    const content = line.replace(re, '').replace(/^\s+|\s+$/g, '');
    for (const mt of matches) {
      let t = parseInt(mt[1], 10) * 60 + parseInt(mt[2], 10);
      if (mt[3]) t += parseInt(mt[3], 10) / (10 ** mt[3].length);
      out.push({ time: Math.round(t * 1000) / 1000, text: content });
    }
  }
  out.sort((a, b) => a.time - b.time);
  return out;
}

function shiftLrcText(text, delta) {
  if (!delta) return text;
  return String(text || '').split('\n').map(line =>
    line.replace(/\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]/g, (full, mm, ss, fr) => {
      let t = parseInt(mm, 10) * 60 + parseInt(ss, 10);
      if (fr) t += parseInt(fr, 10) / (10 ** fr.length);
      t = Math.max(0, Math.round((t + delta) * 10) / 10);
      return `[${lrcTimeFmt(t)}]`;
    })
  ).join('\n');
}

function lyricsModalContent(l) {
  if (!l) return '';
  if (l.synced && l.lines && l.lines.length) return lrcLinesToText(l.lines);
  return l.text || '';
}

function sourceLabel(key) {
  const m = { 'lyrics.ovh': 'Lyrics.ovh', lrclib: 'LRCLib', genius: 'Genius', database: 'Локально', lrc: 'LRC-файл', embedded: 'В тегах' };
  return m[key] || key || '';
}

function updateLyricsButtons(hasText) {
  const toolbar = document.getElementById('lyricsToolbar');
  const under = document.getElementById('lyricsUnder');
  const editBtn = document.getElementById('lyricsEditBtn');
  if (!toolbar || !under) return;
  toolbar.innerHTML = hasText
    ? ''
    : '<button class="btn" onclick="openLyricsModal(true)">Найти текст в интернете</button>';
  if (editBtn) editBtn.style.display = '';
  under.innerHTML = hasText
    ? '<button class="btn btn-ghost lyrics-under-btn" onclick="openLyricsModal(true)">Заменить текстом из интернета</button>'
    : '';
}

function copyLyrics() {
  if (!nowLyrics) {
    showToast('Текст песни не найден', 'error');
    return;
  }
  let text;
  if (nowLyrics.synced && nowLyrics.lines && nowLyrics.lines.length) {
    if (window.confirm('Скопировать текст без таймингов?')) {
      text = nowLyrics.lines.map(l => l.text).join('\n');
    } else {
      text = lrcLinesToText(nowLyrics.lines);
    }
  } else {
    text = nowLyrics.text || '';
  }
  navigator.clipboard.writeText(text)
    .then(() => showToast('Текст скопирован'))
    .catch(() => showToast('Не удалось скопировать', 'error'));
}

function seekLyricLine(time) {
  if (state.currentTrack && nowTrack && state.currentTrack.path === nowTrack.path && audio.src) {
    audio.currentTime = time;
  }
}

let lyricsScrollLockUntil = 0;
let lyricsAutoScrollUntil = 0;
let lastLyricIdx = -1;
let lyricsScrollAnim = null;
let lyricsSeekPending = false;

function cancelLyricsScroll() {
  if (lyricsScrollAnim) {
    cancelAnimationFrame(lyricsScrollAnim);
    lyricsScrollAnim = null;
  }
}

function animateLyricsScroll(scroller, targetTop) {
  cancelLyricsScroll();
  const startTop = scroller.scrollTop;
  const delta = targetTop - startTop;
  const duration = Math.min(700, Math.max(300, Math.abs(delta) * 2.5));
  lyricsAutoScrollUntil = Date.now() + duration + 50;
  const start = performance.now();
  const ease = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
  const step = (now) => {
    const p = Math.min(1, (now - start) / duration);
    scroller.scrollTop = startTop + delta * ease(p);
    if (p < 1) {
      lyricsScrollAnim = requestAnimationFrame(step);
    } else {
      lyricsScrollAnim = null;
    }
  };
  lyricsScrollAnim = requestAnimationFrame(step);
}

function lyricsCenterTop(scroller, active) {
  const ar = active.getBoundingClientRect();
  const sr = scroller.getBoundingClientRect();
  return scroller.scrollTop + (ar.top - (sr.top + sr.height * 0.5));
}

function updateLyricsHighlight() {
  if (!nowLyrics || !nowLyrics.synced) return;
  if (!state.currentTrack || !nowTrack || state.currentTrack.path !== nowTrack.path) return;
  const lines = document.querySelectorAll('#lyricsText .lyrics-line');
  if (!lines.length) return;

  const t = audio.currentTime || 0;
  let idx = 0;
  for (let i = 0; i < nowLyrics.lines.length; i++) {
    if (nowLyrics.lines[i].time <= t) idx = i;
    else break;
  }

  lines.forEach((l, i) => {
    l.classList.toggle('active', i === idx);
    l.classList.toggle('next', i === idx + 1);
  });

  // Ручная перемотка (клик по строке / полоса прогресса): мгновенный перескок к нужному месту
  if (lyricsSeekPending) {
    lyricsSeekPending = false;
    lastLyricIdx = idx;
    const active = lines[idx];
    if (active) {
      const scroller = active.closest('.now-content');
      if (scroller) {
        lyricsAutoScrollUntil = Date.now() + 150;
        scroller.scrollTop = lyricsCenterTop(scroller, active);
      }
    }
    return;
  }

  if (Date.now() < lyricsScrollLockUntil) return;
  if (idx === lastLyricIdx) return;
  lastLyricIdx = idx;
  const active = lines[idx];
  if (!active) return;
  const scroller = active.closest('.now-content');
  if (!scroller) return;
  const targetTop = lyricsCenterTop(scroller, active);
  if (Math.abs(targetTop - scroller.scrollTop) > 1) {
    animateLyricsScroll(scroller, targetTop);
  }
}

(function () {
  const scroller = document.querySelector('.now-content');
  if (!scroller) return;
  const userScroll = () => {
    if (nowTab !== 'lyrics') return;
    cancelLyricsScroll();
    lyricsScrollLockUntil = Date.now() + 12000;
  };
  scroller.addEventListener('wheel', userScroll, { passive: true });
  scroller.addEventListener('touchstart', userScroll, { passive: true });
  scroller.addEventListener('touchmove', userScroll, { passive: true });
  scroller.addEventListener('keydown', userScroll);
  scroller.addEventListener('scroll', () => {
    if (nowTab !== 'lyrics') return;
    if (Date.now() < lyricsAutoScrollUntil) return;
    cancelLyricsScroll();
    lyricsScrollLockUntil = Date.now() + 12000;
  });
})();

async function fetchTrackByPath(path) {
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(path) + '/info');
    if (!res.ok) return null;
    const info = await res.json();
    return (info && info.track) || null;
  } catch (e) {
    return null;
  }
}

function playQueueSingle(track, opts) {
  if (!track) return;
  state.queue = [track];
  state.currentIndex = 0;
  state.shuffleHistory = [];
  playCurrent(opts);
}

async function playByPath(path, contextList, opts) {
  if (!path) return;
  if (state.currentTrack && path === state.currentTrack.path && audio.src) {
    togglePlay();
    return;
  }
  if (state.currentList.length && state.currentList.some(t => t.path === path)) {
    if (state.shuffle && state.currentView === 'library') {
      try {
        const full = await ensureLibraryAll();
        const fullIdx = full.findIndex(t => t.path === path);
        if (fullIdx >= 0) {
          playFromTracks(full, fullIdx, opts);
          return;
        }
      } catch (e) { /* fallback to загруженному чанку */ }
    }
    playFromTracks(state.currentList, state.currentList.findIndex(t => t.path === path), opts);
    return;
  }
  if (contextList && contextList.length) {
    const idx = contextList.findIndex(t => t.path === path);
    if (idx >= 0) {
      playFromTracks(contextList, idx, opts);
      return;
    }
  }
  const t = (state.queue.find(x => x.path === path)) ||
            (nowTrack && nowTrack.path === path ? nowTrack : null);
  if (t) {
    playQueueSingle(t, opts);
    return;
  }
  const fetched = await fetchTrackByPath(path);
  if (fetched) playQueueSingle(fetched, opts);
}

function miniTrackHtml(t, num) {
  return `
  <div class="mini-track ${state.currentTrack && state.currentTrack.path === t.path ? 'active' : ''}"
    data-play="${attr(t.path)}">
    <span class="mini-num">${num + 1}</span>
    <div class="mini-info">
      <div class="mini-title">${escapeHtml(t.title)}</div>
      <div class="mini-artist artist-link" data-artist="${attr(t.artist || '')}" title="Открыть страницу исполнителя" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)">${escapeHtml(t.artist || 'Неизвестный')}</div>
    </div>
    <span class="mini-dur">${formatTime(t.duration)}</span>
  </div>`;
}

function renderAlbumTab(info) {
  const el = document.getElementById('tab-album');
  const album = info.album || {};
  const tracks = album.tracks || [];
  nowAlbumTracks = tracks;
  const cover = info.track && info.track.has_cover && coverSrc(info.track, 'medium')
    ? `<img src="${attr(coverSrc(info.track, 'medium'))}" alt="" onerror="this.style.display='none'">`
    : '';

  el.innerHTML = `
    <div class="album-hero">
      <div class="album-cover">${cover || '&#127911;'}</div>
      <div>
        <div class="album-name">${escapeHtml(album.name || 'Неизвестный альбом')}</div>
        <div class="album-sub">${album.artist ? `<span class="artist-link" data-artist="${attr(album.artist)}" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)">${escapeHtml(album.artist)}</span>` : ''}${info.track && info.track.year ? ' · ' + info.track.year : ''}</div>
      </div>
    </div>
    <div class="panel-track-list">
      ${tracks.length ? tracks.map((t, i) => miniTrackHtml(t, i)).join('') : '<div class="lyrics-empty">Других треков в альбоме нет</div>'}
    </div>`;
}

function renderRecsTab(info) {
  const el = document.getElementById('tab-recs');
  const recs = info.recommendations || [];
  nowRecs = recs;

  el.innerHTML = recs.length
    ? recs.map((r, i) => `
      <div class="rec-card" data-play="${attr(r.path)}">
        <div class="rec-cover">${coverMarkup(r)}</div>
        <div class="rec-info">
          <div class="rec-title">${escapeHtml(r.title)}</div>
          <div class="rec-artist artist-link" data-artist="${attr(r.artist || '')}" title="Открыть страницу исполнителя" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)">${escapeHtml(r.artist || 'Неизвестный')}</div>
        </div>
        <span class="rec-dur">${formatTime(r.duration)}</span>
      </div>`).join('')
    : '<div class="lyrics-empty">Рекомендаций пока нет</div>';
}

function renderArtistTab(info) {
  const el = document.getElementById('tab-artist');
  const artist = info.artist || {};
  const tracks = artist.tracks || [];
  nowArtistTracks = tracks;

  el.innerHTML = `
    <div class="album-hero">
      <div class="album-cover"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z"/></svg></div>
      <div>
        <div class="album-name artist-link" data-artist="${attr(artist.name || '')}" title="Открыть страницу исполнителя" onclick="event.stopPropagation();openArtistPage(this.dataset.artist)">${escapeHtml(artist.name || 'Неизвестный исполнитель')}</div>
        <div class="album-sub">${tracks.length} треков</div>
      </div>
    </div>
    <div class="panel-track-list">
      ${tracks.length ? tracks.map((t, i) => miniTrackHtml(t, i)).join('') : '<div class="lyrics-empty">Треки не найдены</div>'}
    </div>`;
}

// ===== ARTIST PAGE =====
let artistData = null;

function defaultArtistAvatar() {
  return '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z"/></svg>';
}

let pendingArtistAlbum = null;

function openArtistPage(name, albumName) {
  if (!name) return;
  pendingArtistAlbum = albumName || null;
  switchView('artist', name);
}

async function openArtistView(name) {
  const avEl = document.getElementById('artistAvatar');
  document.getElementById('artistName').textContent = name;
  document.getElementById('artistStats').textContent = '';
  avEl.innerHTML = defaultArtistAvatar();
  artistData = null;
  try {
    const res = await fetch('/api/artist?name=' + encodeURIComponent(name));
    if (!res.ok) {
      showToast('Исполнитель не найден', 'error');
      switchView('library');
      return;
    }
    artistData = await res.json();
    document.getElementById('artistName').textContent = artistData.name;
    document.getElementById('artistStats').textContent =
      artistData.stats.tracks + ' треков · ' + artistData.stats.albums + ' альбомов';
    avEl.innerHTML = artistData.avatar
      ? `<img src="${attr(artistData.avatar)}" alt="" onerror="this.parentElement.innerHTML=defaultArtistAvatar()">`
      : defaultArtistAvatar();
    artistTab('tracks');
    const albumName = pendingArtistAlbum;
    pendingArtistAlbum = null;
    if (albumName && (artistData.albums || []).some(a => a.name === albumName)) {
      const idx = artistData.albums.findIndex(a => a.name === albumName);
      openArtistAlbum(idx);
    }
  } catch (e) {
    showToast('Ошибка загрузки: ' + e.message, 'error');
  }
}

function artistTab(tab) {
  document.querySelectorAll('.artist-tab').forEach(b => b.classList.toggle('active', b.dataset.atab === tab));
  document.getElementById('artistPaneTracks').style.display = tab === 'tracks' ? '' : 'none';
  document.getElementById('artistPaneAlbums').style.display = tab === 'albums' ? '' : 'none';
  document.getElementById('artistPaneAlbumDetail').style.display = 'none';
  if (tab === 'tracks') renderArtistTracks();
  else if (tab === 'albums') renderArtistAlbums();
}

function renderArtistTracks() {
  const el = document.getElementById('artistTrackList');
  const tracks = artistData ? artistData.tracks : [];
  el.innerHTML = tracks.length
    ? tracks.map((t, i) => trackItemHtml(t, i, `playFromTracks(artistData.tracks, ${i})`)).join('')
    : '<div class="lyrics-empty">Треки не найдены</div>';
}

function renderArtistAlbums() {
  const el = document.getElementById('artistAlbumGrid');
  const albums = artistData ? artistData.albums : [];
  el.innerHTML = albums.length
    ? albums.map((a, i) => `
      <div class="artist-album-card" onclick="openArtistAlbum(${i})">
        <div class="artist-album-cover">${a.cover_path ? `<img src="/api/cover/${encodeURIComponent(a.cover_path)}?size=medium" alt="" loading="lazy" onerror="this.style.display='none'">` : '&#127911;'}</div>
        <div class="artist-album-info">
          <div class="artist-album-name" title="${escapeHtml(a.name)}">${escapeHtml(a.name)}</div>
          <div class="artist-album-sub">${a.year ? escapeHtml(String(a.year)) + ' · ' : ''}${a.track_count} тр.</div>
        </div>
      </div>`).join('')
    : '<div class="lyrics-empty">Альбомов нет</div>';
}

function openArtistAlbum(idx) {
  const a = artistData && artistData.albums[idx];
  if (!a) return;
  document.getElementById('artistPaneTracks').style.display = 'none';
  document.getElementById('artistPaneAlbums').style.display = 'none';
  const pane = document.getElementById('artistPaneAlbumDetail');
  pane.style.display = '';
  document.getElementById('artistAlbumDetailTitle').textContent = a.name;
  const tracks = artistData.tracks.filter(t => (t.album || 'Без альбома') === a.name);
  document.getElementById('artistAlbumTracks').innerHTML = tracks.length
    ? tracks.map((t, i) => trackItemHtml(t, i, `playArtistAlbum(${idx}, ${i})`)).join('')
    : '<div class="lyrics-empty">Треки не найдены</div>';
}

function playArtistAlbum(idx, i) {
  const a = artistData && artistData.albums[idx];
  if (!a) return;
  const tracks = artistData.tracks.filter(t => (t.album || 'Без альбома') === a.name);
  playFromTracks(tracks, i);
}

function artistBackToAlbums() {
  document.getElementById('artistPaneAlbumDetail').style.display = 'none';
  artistTab('albums');
}

function openArtistEdit() {
  if (!artistData) return;
  document.getElementById('artistEditName').value = artistData.name;
  document.getElementById('artistAvatarQuery').value = '';
  document.getElementById('artistAvatarResults').innerHTML = '';
  document.getElementById('artistAvatarPreview').innerHTML =
    artistData.avatar ? `<img src="${attr(artistData.avatar)}" alt="">` : defaultArtistAvatar();
  document.getElementById('artistEditModal').classList.remove('hidden');
}

function closeArtistEdit(e) {
  if (e && e.target !== e.currentTarget) return;
  document.getElementById('artistEditModal').classList.add('hidden');
}

async function searchArtistAvatars() {
  const name = (document.getElementById('artistAvatarQuery').value.trim()) || artistData.name;
  const el = document.getElementById('artistAvatarResults');
  el.innerHTML = '<div class="lyrics-empty">Поиск аватарок...</div>';
  try {
    const res = await fetch('/api/artist/avatar/search?name=' + encodeURIComponent(name));
    if (!res.ok) throw new Error('Ошибка поиска');
    const data = await res.json();
    const results = data.results || [];
    if (!results.length) {
      el.innerHTML = '<div class="lyrics-empty">Ничего не найдено</div>';
      return;
    }
    el.innerHTML = results.map((r, i) => `
      <div class="cover-thumb" data-i="${i}" title="${escapeHtml(r.artist || r.title)} · ${escapeHtml(r.source)}" onclick="setArtistAvatar('${attr(r.artwork_url)}')">
        <img src="${attr(r.artwork_url)}" alt="" loading="lazy" onerror="this.parentElement.classList.add('broken')">
        <span class="cover-thumb-label">${escapeHtml(r.source || '')}</span>
      </div>`).join('');
  } catch (e) {
    el.innerHTML = '<div class="lyrics-empty">Не удалось найти аватарки</div>';
  }
}

async function setArtistAvatar(url) {
  try {
    const res = await fetch('/api/artist/avatar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: artistData.name, avatar_url: url })
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Не удалось установить аватар');
    }
    const data = await res.json();
    artistData.avatar = data.avatar;
    document.getElementById('artistAvatar').innerHTML = `<img src="${attr(data.avatar)}" alt="">`;
    document.getElementById('artistAvatarPreview').innerHTML = `<img src="${attr(data.avatar)}" alt="">`;
    showToast('Аватар обновлён');
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

async function renameArtistSubmit() {
  const newName = document.getElementById('artistEditName').value.trim();
  if (!newName) { showToast('Введите новое имя', 'error'); return; }
  if (newName === artistData.name) { closeArtistEdit(); return; }
  if (!confirm(`Переименовать «${artistData.name}» в «${newName}»?\nИмя перепишется в тегах всех файлов исполнителя.`)) return;
  try {
    const res = await fetch('/api/artist/rename', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: artistData.name, new_name: newName })
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Ошибка переименования');
    }
    const data = await res.json();
    closeArtistEdit();
    showToast(`Переименовано треков: ${data.renamed}`);
    libraryVersion = null;
    await reloadAfterLibrary();
    switchView('artist', data.name);
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

// ===== WEB METADATA =====
let metaSelected = null;
let metaCandidates = [];

function renderMetaTab(track) {
  if (!track) return;
  document.getElementById('metaTitle').value = track.title || '';
  document.getElementById('metaArtist').value = track.artist || '';
  document.getElementById('metaAlbum').value = track.album || '';
  document.getElementById('metaGenre').value = track.genre || '';
  document.getElementById('metaYear').value = track.year || '';
  document.getElementById('metaQuery').value = '';
  metaSelected = null;
  document.getElementById('metaResults').innerHTML = '';
  document.getElementById('coverQuery').value = '';
  document.getElementById('coverResults').innerHTML = '';
  document.getElementById('coverApplyBtn').style.display = 'none';
  coverSelected = null;
  const qEl = document.getElementById('metaQuality');
  if (qEl) qEl.innerHTML = qualityMarkup(track);
}

function qualityMarkup(t) {
  if (!t) return '';
  const ext = ((t.path || '').substring((t.path || '').lastIndexOf('.') + 1)).toUpperCase();
  const parts = [ext || 'AUDIO'];
  if (t.bitrate) parts.push(Math.round(t.bitrate / 1000) + ' kbps');
  if (t.bits_per_sample) parts.push(t.bits_per_sample + ' bit');
  if (t.sample_rate) parts.push((t.sample_rate / 1000).toFixed(1).replace(/\.0$/, '') + ' kHz');
  return `<div class="meta-quality-label">Качество</div><div class="meta-quality-value">${escapeHtml(parts.join(' · '))}</div>`;
}

function autoMetaQuery() {
  const t = nowTrack;
  if (!t) return;
  let q = (t.filename || '').replace(/\.[^.]+$/, '').replace(/[_\u2013\u2014]/g, ' ');
  q = q.replace(/\s*[-–]\s*/g, ' ');
  const already = [t.artist, t.title].filter(Boolean).join(' ').trim();
  document.getElementById('metaQuery').value = (already || q).trim();
  loadMetaCandidates();
}

async function loadMetaCandidates() {
  if (!nowTrack) {
    showToast('Сначала выберите трек', 'error');
    return;
  }
  let q = document.getElementById('metaQuery').value.trim();
  if (!q) {
    q = [nowTrack.artist, nowTrack.title].filter(Boolean).join(' ');
  }
  const el = document.getElementById('metaResults');
  el.innerHTML = '<div class="lyrics-empty">Поиск в интернете...</div>';
  metaSelected = null;
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(nowTrack.path) + '/metadata/search?q=' + encodeURIComponent(q));
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Ошибка поиска');
    }
    const data = await res.json();
    const results = data.results || [];
    if (!results.length) {
      el.innerHTML = '<div class="lyrics-empty">Ничего не найдено</div>';
      return;
    }
    el.innerHTML = results.map((r, i) => `
      <div class="meta-result" data-i="${i}" onclick="selectMetaCandidate(${i})">
        <img class="meta-thumb" src="${r.artwork_url}" alt="" onerror="this.style.display='none'">
        <div class="meta-result-info">
          <div class="meta-result-title">${escapeHtml(r.title)}</div>
          <div class="meta-result-artist">${escapeHtml(r.artist)}</div>
          <div class="meta-result-album">${escapeHtml(r.album)}${r.year ? ' · ' + r.year : ''}</div>
        </div>
      </div>`).join('');
    metaCandidates = results;
  } catch (e) {
    el.innerHTML = '<div class="lyrics-empty">Ошибка: ' + escapeHtml(e.message) + '</div>';
  }
}

function selectMetaCandidate(i) {
  metaSelected = i;
  document.querySelectorAll('.meta-result').forEach((el, j) => el.classList.toggle('selected', j === i));
  const c = metaCandidates[i];
  if (!c) return;
  document.getElementById('metaTitle').value = c.title;
  document.getElementById('metaArtist').value = c.artist;
  document.getElementById('metaAlbum').value = c.album;
  if (c.genre) document.getElementById('metaGenre').value = c.genre;
  if (c.year) document.getElementById('metaYear').value = c.year;
}

async function applyMetaCandidate() {
  if (!nowTrack) return;
  const val = id => document.getElementById(id).value.trim();
  const year = parseInt(document.getElementById('metaYear').value, 10) || 0;
  const payload = {
    title: val('metaTitle'),
    artist: val('metaArtist'),
    album: val('metaAlbum')
  };
  const genre = val('metaGenre');
  if (genre) payload.genre = genre;
  if (year) payload.year = year;
  if (metaSelected !== null && metaCandidates[metaSelected] && metaCandidates[metaSelected].artwork_url) {
    payload.cover_url = metaCandidates[metaSelected].artwork_url;
  }
  if (coverSelected !== null && coverCandidates[coverSelected] && coverCandidates[coverSelected].artwork_url) {
    payload.cover_url = coverCandidates[coverSelected].artwork_url;
  }
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(nowTrack.path) + '/metadata', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Ошибка сохранения');
    }
    showToast('Метаданные сохранены');
    await refreshAfterMetadata();
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

// ===== COVER SEARCH =====
let coverCandidates = [];
let coverSelected = null;

function autoCoverQuery() {
  const t = nowTrack;
  if (!t) return;
  const q = [t.album, t.artist, t.title].filter(Boolean).join(' ');
  document.getElementById('coverQuery').value = q.trim();
  loadCoverCandidates();
}

async function loadCoverCandidates() {
  if (!nowTrack) {
    showToast('Сначала выберите трек', 'error');
    return;
  }
  let q = document.getElementById('coverQuery').value.trim();
  if (!q) {
    q = [nowTrack.album, nowTrack.artist, nowTrack.title].filter(Boolean).join(' ');
  }
  const el = document.getElementById('coverResults');
  el.innerHTML = '<div class="lyrics-empty">Поиск обложек...</div>';
  coverSelected = null;
  document.getElementById('coverApplyBtn').style.display = 'none';
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(nowTrack.path) + '/cover/search?q=' + encodeURIComponent(q));
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Ошибка поиска');
    }
    const data = await res.json();
    const results = data.results || [];
    if (!results.length) {
      el.innerHTML = '<div class="lyrics-empty">Ничего не найдено</div>';
      return;
    }
    el.innerHTML = results.map((r, i) => `
      <div class="cover-thumb" data-i="${i}" title="${escapeHtml(r.title)} — ${escapeHtml(r.artist)}" onclick="selectCover(${i})">
        <img src="${r.artwork_url}" alt="" loading="lazy" onerror="this.parentElement.classList.add('broken')">
        <span class="cover-thumb-label">${escapeHtml(r.title)}</span>
      </div>`).join('');
    coverCandidates = results;
  } catch (e) {
    el.innerHTML = '<div class="lyrics-empty">Ошибка: ' + escapeHtml(e.message) + '</div>';
  }
}

function selectCover(i) {
  coverSelected = i;
  document.querySelectorAll('.cover-thumb').forEach((el, j) => el.classList.toggle('selected', j === i));
  document.getElementById('coverApplyBtn').style.display = 'block';
}

async function applyCover() {
  if (coverSelected === null || !nowTrack) return;
  const c = coverCandidates[coverSelected];
  if (!c || !c.artwork_url) return;
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(nowTrack.path) + '/metadata', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cover_url: c.artwork_url })
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Ошибка применения');
    }
    showToast('Обложка сохранена');
    await refreshAfterMetadata();
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

async function refreshAfterMetadata() {
  await reloadAfterLibrary();
}

async function reloadAfterLibrary() {
  const view = state.currentView;
  await loadLibrary({ reset: true });
  await loadUserPlaylists();
  if (state.currentTrack) {
    const fresh = state.tracks.find(t => t.path === state.currentTrack.path);
    if (fresh) {
      Object.assign(state.currentTrack, fresh);
      state.queue.forEach(q => { if (q.path === state.currentTrack.path) Object.assign(q, fresh); });
      state.currentList.forEach(q => { if (q.path === state.currentTrack.path) Object.assign(q, fresh); });
      updatePlayerUI();
      updatePlayerCover(state.currentTrack);
    }
  }
  if (view === 'playlist' && currentPlaylistId) openPlaylistView(currentPlaylistId);
  else if (view === 'playlists') renderPlaylistsGrid();
  else if (view === 'search') {
    const q = document.getElementById('searchInput').value.trim();
    if (q) handleSearch(q); else switchView('library');
  }
  else if (view === 'library') renderLibrary();
  else if (view === 'dupes') loadDuplicates();
  if (nowTrack) {
    openNowPanel(nowTrack.path, { forceOpen: false });
  }
}

async function rescanLibrary() {
  const btn = document.getElementById('rescanBtn');
  if (btn.disabled) return;
  btn.disabled = true;
  btn.classList.add('spinning');
  try {
    const res = await fetch('/api/rescan', { method: 'POST' });
    const data = await res.json();
    if (data.status === 'busy') {
      showToast('Сканирование уже идёт', '');
    } else {
      showToast(`Библиотека обновлена: +${data.added} −${data.removed} · всего ${data.total}`);
    }
    libraryVersion = null;
    await checkLibraryVersion();
    await reloadAfterLibrary();
  } catch (e) {
    showToast('Ошибка сканирования: ' + e.message, 'error');
  } finally {
    btn.disabled = false;
    btn.classList.remove('spinning');
  }
}

let libraryVersion = null;

async function checkLibraryVersion() {
  if (sseConnected) return;
  try {
    const res = await fetch('/api/library/version');
    const data = await res.json();
    if (libraryVersion === null) {
      libraryVersion = data.version;
      return;
    }
    if (data.version !== libraryVersion) {
      libraryVersion = data.version;
      await reloadAfterLibrary();
    }
  } catch (e) {}
}

window.addEventListener('focus', () => checkLibraryVersion());
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') checkLibraryVersion();
});
setInterval(() => checkLibraryVersion(), 30000);

// ===== REALTIME EVENTS (SSE) =====
let sseConnected = false;

function initEvents() {
  const es = new EventSource('/api/events');
  es.onopen = () => { sseConnected = true; };
  es.onmessage = (e) => {
    sseConnected = true;
    let msg;
    try { msg = JSON.parse(e.data); } catch (err) { return; }
    if (msg && msg.type) handleServerEvent(msg);
  };
  es.onerror = () => { sseConnected = false; };
}

function upsertTrack(t) {
  if (!t || !t.path) return;
  const idx = state.tracks.findIndex(x => x.path === t.path);
  if (idx >= 0) state.tracks[idx] = t;
  else state.tracks.push(t);
}

function removeTrackFromState(path) {
  state.tracks = state.tracks.filter(x => x.path !== path);
  if (state.currentTrack && state.currentTrack.path === path) {
    stopPlayback();
  }
}

function syncTrackCopies(t) {
  if (state.currentTrack && state.currentTrack.path === t.path) {
    Object.assign(state.currentTrack, t);
    updatePlayerUI();
    updatePlayerCover(state.currentTrack);
  }
  state.queue.forEach(q => { if (q.path === t.path) Object.assign(q, t); });
  state.currentList.forEach(q => { if (q.path === t.path) Object.assign(q, t); });
  if (nowTrack && nowTrack.path === t.path) {
    Object.assign(nowTrack, t);
    document.getElementById('nowPanelTitle').textContent = t.title || t.filename;
    const na = document.getElementById('nowPanelArtist');
    na.classList.toggle('artist-link', !!t.artist);
    if (t.artist) na.dataset.artist = t.artist; else delete na.dataset.artist;
    na.textContent = t.artist || 'Неизвестный исполнитель';
    document.getElementById('nowPanelCover').innerHTML = coverMarkup(t);
    renderMetaTab(t);
    openNowPanel(t.path, { forceOpen: false });
  }
}

function updateLibraryCount() {
  const el = document.getElementById('statTracks');
  if (el) el.textContent = state.libraryTotal;
}

function handleServerEvent(msg) {
  const type = msg.type;
  if (type === 'library_updated') {
    reloadAfterLibrary();
  } else if (type === 'track_added' || type === 'track_updated' || type === 'track_removed') {
    scheduleLibraryEvents(msg);
  } else if (type === 'playlist_updated') {
    refreshPlaylistAfterEvent(msg.playlist_id);
  } else if (type === 'lyrics_updated') {
    if (nowTrack && nowTrack.path === msg.path) refreshNowLyrics();
  } else if (type === 'selections_updated') {
    if (state.currentView === 'selections') openSelections();
    if (document.getElementById('settingsModal') && !document.getElementById('settingsModal').classList.contains('hidden')) {
      renderSelStatusPanel();
    }
  } else if (type === 'selections_progress') {
    updateSelStatusProgress(msg);
  }
}

async function refreshPlaylistAfterEvent(pid) {
  await loadUserPlaylists();
  if (state.currentView === 'playlist' && currentPlaylistId === pid) {
    openPlaylistView(pid);
  } else if (state.currentView === 'playlists') {
    renderPlaylistsGrid();
  }
}

async function refreshNowLyrics() {
  try {
    const res = await fetch(`/api/track/${encodeURIComponent(nowTrack.path)}/lyrics`);
    nowLyrics = await res.json();
    renderLyrics();
  } catch (e) {}
}

// ---- инкрементальный patch списка библиотеки ----
let libIndex = new Map();

function buildLibIndex() {
  libIndex = new Map();
  const list = state.currentList || [];
  for (let i = 0; i < list.length; i++) libIndex.set(list[i].path, i);
}

function insertTrackNode(t) {
  if (!t || !t.path) return;
  if (!state.tracks.length) {
    renderLibrary();
    return;
  }
  state.currentList = sortedLibraryList();
  buildLibIndex();
  renderLibrary();
}

function removeTrackNode(path) {
  if (!state.tracks.length) return;
  state.currentList = sortedLibraryList();
  buildLibIndex();
  renderLibrary();
}

let libEventTimer = null;
let libEvents = [];

function scheduleLibraryEvents(msg) {
  libEvents.push(msg);
  if (libEventTimer) clearTimeout(libEventTimer);
  libEventTimer = setTimeout(flushLibraryEvents, 180);
}

function flushLibraryEvents() {
  libEventTimer = null;
  if (!libEvents.length) return;
  const events = libEvents;
  libEvents = [];

  const added = [], removed = [], updated = [];
  for (const m of events) {
    if (m.type === 'track_added') { upsertTrack(m.track); added.push(m.track); }
    else if (m.type === 'track_updated') { upsertTrack(m.track); updated.push(m.track); }
    else if (m.type === 'track_removed') { removeTrackFromState(m.path); removed.push(m.path); }
  }
  for (const t of updated) syncTrackCopies(t);
  state.libraryTotal = Math.max(0, (Number(state.libraryTotal) || 0) + added.length - removed.length);
  updateLibraryCount();

  if (state.currentView !== 'library') return;
  if (!state.tracks.length) {
    renderLibrary();
    return;
  }
  if (added.length + removed.length + updated.length > 3) {
    renderLibrary();
    return;
  }
  for (const t of added) insertTrackNode(t);
  for (const p of removed) removeTrackNode(p);
  for (const t of updated) insertTrackNode(t);
}

// ===== LYRICS MODAL =====
let lmVariants = [];
let lmVariantIdx = -1;
let lmShift = 0;
let lmSyncTimer = null;
let lmTextVersion = 0;
let lmPreviewSig = '';
let lmCachedLines = null;
let lmCachedVersion = -1;
let lmInputTimer = null;

function getLmLines() {
  if (lmCachedVersion !== lmTextVersion) {
    lmCachedLines = parseLrcText(document.getElementById('lmText').value);
    lmCachedVersion = lmTextVersion;
  }
  return lmCachedLines;
}

const LM_SIZE_KEY = 'lmModalSize';
const LM_MIN_W = 720, LM_MIN_H = 420;
let lmDragBusy = false;

function lmModalMaxW() { return window.innerWidth - 32; }
function lmModalMaxH() { return Math.floor(window.innerHeight * 0.96); }

function applyLmModalSize() {
  const modal = document.querySelector('.lyrics-modal');
  if (!modal) return;
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(LM_SIZE_KEY) || 'null'); } catch (e) {}
  if (!saved || !saved.w) return;
  const w = Math.min(Math.max(saved.w, LM_MIN_W), lmModalMaxW());
  const h = Math.min(Math.max(saved.h, LM_MIN_H), lmModalMaxH());
  modal.style.width = w + 'px';
  modal.style.height = h + 'px';
}

function initLmResize() {
  const modal = document.querySelector('.lyrics-modal');
  const handle = document.getElementById('lmResize');
  if (!modal || !handle) return;
  handle.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    lmDragBusy = true;
    const startX = e.clientX, startY = e.clientY;
    const startW = modal.offsetWidth, startH = modal.offsetHeight;
    const cleanup = () => {
      handle.removeEventListener('pointermove', move);
      handle.removeEventListener('pointerup', up);
      handle.removeEventListener('pointercancel', cancel);
      document.body.classList.remove('lm-dragging');
    };
    const move = (ev) => {
      const w = Math.min(Math.max(startW + ev.clientX - startX, LM_MIN_W), lmModalMaxW());
      const h = Math.min(Math.max(startH + ev.clientY - startY, LM_MIN_H), lmModalMaxH());
      modal.style.width = w + 'px';
      modal.style.height = h + 'px';
      updateLmHighlight();
    };
    const up = () => {
      try { handle.releasePointerCapture(e.pointerId); } catch (err) {}
      cleanup();
      try {
        localStorage.setItem(LM_SIZE_KEY,
          JSON.stringify({ w: modal.offsetWidth, h: modal.offsetHeight }));
      } catch (err) {}
      setTimeout(() => { lmDragBusy = false; }, 250);
    };
    const cancel = () => {
      try { handle.releasePointerCapture(e.pointerId); } catch (err) {}
      lmDragBusy = false;
      cleanup();
    };
    try { handle.setPointerCapture(e.pointerId); } catch (err) {}
    document.body.classList.add('lm-dragging');
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', up);
    handle.addEventListener('pointercancel', cancel);
  });
}

function openLyricsModal(autoSearch) {
  const modal = document.getElementById('lyricsModal');
  if (!modal) return;
  applyLmModalSize();
  modal.classList.remove('hidden');
  lmVariants = [];
  lmVariantIdx = -1;
  lmShift = 0;
  lmTextVersion++;
  const area = document.getElementById('lmText');
  area.value = lyricsModalContent(nowLyrics);
  updateLmHighlight();
  const track = nowTrack || state.currentTrack || {};
  document.getElementById('lmTrack').textContent =
    (track.artist || '') + ' — ' + (track.title || track.filename || '');
  updateLmShiftUI();
  renderLmVariantChips();
  renderLmSync();
  updatePlayIcons();
  updateLmPlayerUI();
  if (autoSearch) searchLyricsVariants();
  else area.focus();
}

function closeLyricsModal(e) {
  const modal = document.getElementById('lyricsModal');
  if (!modal) return;
  if (e && e.target !== modal) return;
  if (e && lmDragBusy) return;
  modal.classList.add('hidden');
  if (lmInputTimer) {
    clearTimeout(lmInputTimer);
    lmInputTimer = null;
  }
  stopLmPreview();
}

async function searchLyricsVariants() {
  if (!nowTrack) {
    showToast('Сначала выберите трек', 'error');
    return;
  }
  const list = document.getElementById('lmVariants');
  const btn = document.getElementById('lmSearchBtn');
  list.innerHTML = '<div class="lm-variants-empty">Поиск…</div>';
  btn.disabled = true;
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(nowTrack.path) + '/lyrics/search'
      + '?artist=' + encodeURIComponent(nowTrack.artist || '')
      + '&title=' + encodeURIComponent(nowTrack.title || ''));
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Текст не найден');
    }
    const data = await res.json();
    lmVariants = data.variants || [];
    renderLmVariantChips();
    if (lmVariants.length) {
      applyLyricsVariant(0);
      showToast('Найдено вариантов: ' + lmVariants.length);
    } else {
      list.innerHTML = '<div class="lm-variants-empty">Варианты не найдены</div>';
    }
  } catch (e) {
    list.innerHTML = '';
    showToast(e.message, 'error');
  } finally {
    btn.disabled = false;
  }
}

function renderLmVariantChips() {
  const list = document.getElementById('lmVariants');
  const badge = document.getElementById('lmVariantCount');
  if (badge) badge.textContent = lmVariants.length ? String(lmVariants.length) : '';
  if (!list) return;
  if (!lmVariants.length) {
    list.innerHTML = '';
    return;
  }
  list.innerHTML = lmVariants.map((v, i) =>
    `<button class="lm-variant${i === lmVariantIdx ? ' active' : ''}" data-i="${i}" onclick="selectLmVariant(${i})">
       <span class="lm-variant-src">${sourceLabel(v.source)}${v.synced ? ' · синхр.' : ''}</span>
       <span class="lm-variant-name">${escapeHtml(v.name || '')}</span>
       <span class="lm-variant-preview">${escapeHtml((v.synced && v.lines && v.lines.length ? v.lines[0].text : v.text || '').split('\n')[0].slice(0, 60))}</span>
     </button>`).join('');
}

function selectLmVariant(i) {
  applyLyricsVariant(i);
}

function applyLyricsVariant(i) {
  const v = lmVariants[i];
  if (!v) return;
  lmVariantIdx = i;
  lmShift = 0;
  lmTextVersion++;
  document.getElementById('lmText').value = lyricsModalContent(v);
  updateLmHighlight();
  renderLmVariantChips();
  renderLmSync();
}

function updateLmShiftUI() {
  const el = document.getElementById('lmShiftVal');
  if (el) el.textContent = (lmShift > 0 ? '+' : '') + lmShift.toFixed(1).replace('.', ',') + ' с';
}

function shiftLyrics(delta) {
  lmShift = Math.round((lmShift + delta) * 10) / 10;
  const area = document.getElementById('lmText');
  lmTextVersion++;
  area.value = shiftLrcText(area.value, delta);
  updateLmHighlight();
  updateLmShiftUI();
  renderLmPreview();
}

function resetLyricsShift() {
  if (!lmShift) return;
  const area = document.getElementById('lmText');
  lmTextVersion++;
  area.value = shiftLrcText(area.value, -lmShift);
  lmShift = 0;
  updateLmHighlight();
  updateLmShiftUI();
  renderLmPreview();
}

function updateLmMeta() {
  const area = document.getElementById('lmText');
  if (!area) return;
  const status = document.getElementById('lmEditorStatus');
  const count = document.getElementById('lmCount');
  const syncBadge = document.getElementById('lmSyncBadge');
  const vCount = document.getElementById('lmVariantCount');
  const lines = getLmLines();
  const text = area.value;
  const nLines = text ? text.split('\n').length : 0;
  if (status) {
    status.textContent = lines.length ? 'Синхр. · ' + lines.length + ' стр.' : 'Обычный текст';
    status.classList.toggle('lm-status-synced', !!lines.length);
  }
  if (count) count.textContent = nLines + ' стр. · ' + text.length + ' симв.';
  if (syncBadge) syncBadge.textContent = lines.length ? lines.length + ' строк' : 'нет';
  if (vCount) vCount.textContent = lmVariants.length ? String(lmVariants.length) : '';
}

const LRC_TS_RE = /\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]/g;

function updateLmHighlight() {
  const ta = document.getElementById('lmText');
  const mirror = document.getElementById('lmCodeMirror');
  if (!ta || !mirror) return;
  mirror.style.width = ta.clientWidth + 'px';
  const text = ta.value;
  if (mirror.dataset.src !== text) {
    mirror.dataset.src = text;
    let html = '';
    let last = 0, m;
    LRC_TS_RE.lastIndex = 0;
    while ((m = LRC_TS_RE.exec(text)) !== null) {
      html += escapeHtml(text.slice(last, m.index));
      html += '<span class="lm-ts">' + m[0] + '</span>';
      last = m.index + m[0].length;
    }
    html += escapeHtml(text.slice(last));
    mirror.innerHTML = html;
  }
  mirror.scrollTop = ta.scrollTop;
  mirror.scrollLeft = ta.scrollLeft;
}

function renderLmSync() {
  const sync = document.getElementById('lmSync');
  if (!sync) return;
  const synced = !!getLmLines().length;
  const modalOpen = !document.getElementById('lyricsModal').classList.contains('hidden');
  if (synced && modalOpen) {
    if (!lmSyncTimer) startLmPreview();
  } else {
    stopLmPreview();
  }
  renderLmPreview();
  updateLmMeta();
}

function renderLmPreview() {
  const wrap = document.getElementById('lmPreview');
  if (!wrap) return;
  const lines = getLmLines();
  if (!lines.length) {
    if (wrap.dataset.empty !== '1') {
      wrap.dataset.empty = '1';
      wrap.innerHTML = '<div class="lm-preview-empty">Нет синхронизированного текста</div>';
    }
    lmPreviewSig = '';
    return;
  }
  if (wrap.dataset.empty === '1') wrap.dataset.empty = '0';
  const t = audio.currentTime || 0;
  let idx = 0;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].time <= t) idx = i;
    else break;
  }
  const from = Math.max(0, idx - 4);
  const to = Math.min(lines.length, idx + 5);
  const sig = lines.length + ':' + from + ':' + to + ':' + idx + ':' + lmTextVersion;
  if (sig === lmPreviewSig) return;
  lmPreviewSig = sig;
  wrap.innerHTML = lines.slice(from, to).map((l, j) => {
    const li = from + j;
    const cls = li === idx ? ' active' : (li === idx + 1 ? ' next' : '');
    return `<div class="lm-preview-line${cls}"><span class="lm-preview-time">${lrcTimeFmt(l.time)}</span>${escapeHtml(l.text || '&nbsp;')}</div>`;
  }).join('');
}

function startLmPreview() {
  stopLmPreview();
  renderLmPreview();
  lmSyncTimer = setInterval(() => renderLmPreview(), 500);
}

function stopLmPreview() {
  if (lmSyncTimer) {
    clearInterval(lmSyncTimer);
    lmSyncTimer = null;
  }
}

async function saveLyricsModal() {
  if (!nowTrack) {
    showToast('Сначала выберите трек', 'error');
    return;
  }
  const text = document.getElementById('lmText').value;
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(nowTrack.path) + '/lyrics', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text })
    });
    if (!res.ok) throw new Error('Ошибка сохранения');
    showToast('Текст сохранён');
    closeLyricsModal();
    if (nowTrack) openNowPanel(nowTrack.path, { forceOpen: false });
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  }
}

// ===== ПОИСК И ДОБАВЛЕНИЕ ИЗ ИНТЕРНЕТА =====
let webResults = [];
let webExisting = [];
let webPreviewIdx = -1;
let webSearchQuery = '';
let webSearchLimit = 6;
let webSource = '';
let webES = null; // активный EventSource потокового поиска
const WEB_LIMIT_STEP = 6;

function webSearch() {
  const q = document.getElementById('webSearchInput').value.trim();
  if (!q) return;
  webSearchQuery = q;
  webSearchLimit = WEB_LIMIT_STEP;
  webResults = [];
  webSource = '';
  const el = document.getElementById('webResults');
  el.innerHTML = '<div class="web-loading">Поиск в источниках…</div>';
  if (webES) { webES.close(); webES = null; }
  const es = new EventSource('/api/web/search/stream?q=' + encodeURIComponent(q) + '&limit=' + webSearchLimit);
  webES = es;
  const finish = () => {
    if (webES === es) webES = null;
    es.close();
    renderWebResults();
  };
  es.addEventListener('results', (e) => {
    let data;
    try { data = JSON.parse(e.data); } catch { return; }
    if (!data.results || !data.results.length) return;
    const seen = new Set(webResults.map(r => r.url));
    const fresh = (data.results || []).filter(r => !seen.has(r.url));
    webResults = webResults.concat(fresh);
    if (data.source && webSource.split(' · ').indexOf(data.source) === -1) {
      webSource = webSource ? webSource + ' · ' + data.source : data.source;
    }
    renderWebResults();
  });
  es.addEventListener('done', finish);
  es.addEventListener('error', finish);
}

async function loadMoreWebResults() {
  if (!webSearchQuery) return;
  webSearchLimit += WEB_LIMIT_STEP;
  const btn = document.getElementById('webMoreBtn');
  if (btn) { btn.disabled = true; btn.textContent = 'Загрузка…'; }
  try {
    const res = await fetch('/api/web/search?q=' + encodeURIComponent(webSearchQuery) + '&limit=' + webSearchLimit);
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Поиск не удался');
    }
    const data = await res.json();
    const seen = new Set(webResults.map(r => r.url));
    const fresh = (data.results || []).filter(r => !seen.has(r.url));
    webResults = webResults.concat(fresh);
    webSource = data.source || webSource;
    renderWebResults();
  } catch (e) {
    showToast(e.message, 'error');
    if (btn) { btn.disabled = false; btn.textContent = 'Показать ещё'; }
  }
}

function renderWebResults() {
  const el = document.getElementById('webResults');
  const res = webResults;
  const searching = webES != null;
  if (!res.length) {
    el.innerHTML = searching
      ? '<div class="web-loading">Поиск в источниках…</div>'
      : '<p class="web-empty">Ничего не найдено</p>';
    return;
  }
  el.innerHTML = '<div class="web-source-hint">Источник: ' + escapeHtml(webSource) + '</div>' +
    res.map((r, i) => `
      <div class="web-result${webPreviewIdx === i && state.currentTrack && state.currentTrack.isWeb && state.isPlaying ? ' playing' : ''}" data-i="${i}">
        <div class="web-thumb-wrap">
          <div class="web-thumb">${r.thumbnail ? `<img src="${escapeHtml(r.thumbnail)}" loading="lazy" onerror="this.style.display='none'">` : ''}</div>
          <button class="web-play-btn" data-i="${i}" onclick="webPreview(this.dataset.i)" title="Прослушать">${webPreviewIdx === i && state.currentTrack && state.currentTrack.isWeb ? icon('pause') : icon('play')}</button>
        </div>
        <div class="web-info">
          <div class="web-title-row"><span class="web-title">${escapeHtml(r.title)}</span>${r.source ? `<span class="web-source-badge">${escapeHtml(r.source)}</span>` : ''}</div>
          <div class="web-artist">${escapeHtml(r.artist || 'Неизвестный')} · ${formatTime(r.duration)}</div>
          <div class="web-exists" data-i="${i}"></div>
        </div>
        <button class="btn btn-primary web-add-btn" data-i="${i}" onclick="webAdd(this.dataset.i)">Добавить</button>
      </div>`).join('') +
    (searching ? '<div class="web-loading">Ищем в остальных источниках…</div>' : '') +
    '<button class="btn web-more-btn" id="webMoreBtn" onclick="loadMoreWebResults()">Показать ещё</button>';
  checkWebLibrary();
}

async function checkWebLibrary() {
  if (!webResults.length) return;
  try {
    const res = await fetch('/api/web/check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tracks: webResults.map(r => ({ title: r.title, artist: r.artist, duration: r.duration })) })
    });
    if (!res.ok) return;
    const data = await res.json();
    webExisting = (data.results || []).map(r => r.matches || []);
    webExisting.forEach((matches, i) => {
      const el = document.querySelector(`.web-exists[data-i="${i}"]`);
      if (!el) return;
      if (matches.length) {
        el.classList.add('show');
        el.textContent = '⚠ уже в библиотеке';
        el.title = matches.map(m => (m.title || '') + ' — ' + (m.artist || '') + ' (' + (m.folder || '—') + ')').join('\n');
      }
    });
  } catch (e) { /* метка не критична */ }
}

async function webPreview(i) {
  i = +i;
  const r = webResults[i];
  if (!r) return;
  if (webPreviewIdx === i && state.currentTrack && state.currentTrack.isWeb) {
    togglePlay();
    return;
  }
  playWebTrack(i);
}

function playWebTrack(i) {
  const r = webResults[i];
  if (!r) return;
  webPreviewIdx = i;
  const t = {
    path: 'web:' + r.url,
    title: r.title,
    artist: r.artist || 'Неизвестный исполнитель',
    duration: r.duration,
    has_cover: false,
    isWeb: true,
    isWebUrl: r.url
  };
  state.currentTrack = t;
  audio.src = '/api/web/preview?url=' + encodeURIComponent(r.url);
  audio.onerror = () => {
    if (webPreviewIdx !== i) return;
    showToast('Не удалось воспроизвести превью', 'error');
    audio.onerror = null;
    resetWebPreviewButtons();
  };
  audio.play().catch(() => {
    showToast('Не удалось воспроизвести превью', 'error');
    resetWebPreviewButtons();
  });
  state.isPlaying = true;
  updatePlayIcons();
  updatePlayerUI();
  updatePlayerCover(t);
  updateWebPreviewButtons();
  updateMediaSession();
  updateCoverState();
  document.getElementById('currentTime').textContent = '0:00';
  document.getElementById('totalTime').textContent = formatTime(r.duration);
}

function refreshWebSrc() {
  const t = state.currentTrack;
  if (!t || !t.isWeb || !t.isWebUrl) return;
  const pos = audio.currentTime;
  audio.src = '/api/web/preview?url=' + encodeURIComponent(t.isWebUrl) + '&t=' + Date.now();
  const onMeta = () => {
    audio.removeEventListener('loadedmetadata', onMeta);
    if (pos > 0.5 && state.currentTrack && state.currentTrack.isWeb) {
      try { audio.currentTime = pos; } catch (e) {}
    }
  };
  audio.addEventListener('loadedmetadata', onMeta);
  audio.play().catch(() => {});
}

function resetWebPreviewButtons() {
  webPreviewIdx = -1;
  document.querySelectorAll('.web-play-btn').forEach(b => b.innerHTML = icon('play'));
  document.querySelectorAll('.web-result').forEach(el => el.classList.remove('playing'));
}

function updateWebPreviewButtons() {
  const active = i => webPreviewIdx === i && state.currentTrack && state.currentTrack.isWeb && state.isPlaying;
  document.querySelectorAll('.web-play-btn').forEach((b, i) => {
    b.innerHTML = active(i) ? icon('pause') : icon('play');
  });
  document.querySelectorAll('.web-result').forEach((el, i) => {
    el.classList.toggle('playing', active(i));
  });
}

function updateDupesPreviewButtons() {
  const cur = state.currentTrack;
  const playing = cur && state.isPlaying;
  document.querySelectorAll('.web-preview-btn').forEach(b => {
    const active = playing && cur.path === b.dataset.path;
    b.innerHTML = active ? icon('pause') : icon('play');
    b.classList.toggle('playing', active);
  });
}

async function webAdd(i) {
  const r = webResults[i];
  if (!r) return;
  const btn = document.querySelector(`.web-add-btn[data-i="${i}"]`);
  if (!btn || btn.disabled) return;
  const existing = webExisting[i];
  if (existing && existing.length) {
    const m = existing[0];
    const ok = confirm('В библиотеке уже есть:\n«' + m.title + '» — ' + (m.artist || 'Неизвестный') + ' (' + (m.folder || '—') + ')\n\nСкачать всё равно?');
    if (!ok) return;
  }
  btn.disabled = true;
  btn.textContent = 'Скачивание…';
  try {
    const res = await fetch('/api/web/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: r.url, title: r.title, artist: r.artist, thumbnail: r.thumbnail || '' })
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Скачивание не удалось');
    }
    const d = await res.json();
    showDlProgress(d.download_id);
    const fin = await pollDownload(d.download_id);
    hideDlProgress();
    if (fin.status === 'done') {
      showToast('Скачано: ' + (fin.filename || ''));
      btn.textContent = 'Добавлено ✓';
      libraryVersion = null;
      await checkLibraryVersion();
      await reloadAfterLibrary();
    } else {
      btn.disabled = false;
      btn.textContent = 'Добавить';
      if (fin.status === 'cancelled') {
        showToast('Загрузка отменена');
      } else {
        showToast('Ошибка: ' + (fin.detail || 'загрузка не удалась'), 'error');
      }
    }
  } catch (e) {
    hideDlProgress();
    showToast('Ошибка: ' + e.message, 'error');
    btn.disabled = false;
    btn.textContent = 'Добавить';
  }
}

function pollDownload(downloadId) {
  return new Promise((resolve) => {
    const timer = setInterval(async () => {
      try {
        const res = await fetch('/api/web/download/progress/' + downloadId);
        if (!res.ok) {
          clearInterval(timer);
          resolve({ status: 'error', detail: 'Загрузка не найдена' });
          return;
        }
        const s = await res.json();
        updateDlRing(s);
        if (s.status === 'done' || s.status === 'error' || s.status === 'cancelled') {
          clearInterval(timer);
          resolve(s);
        }
      } catch (e) {
        clearInterval(timer);
        resolve({ status: 'error', detail: e.message });
      }
    }, 400);
  });
}

function showDlProgress(downloadId) {
  let wrap = document.getElementById('dlProgress');
  if (!wrap) {
    wrap = document.createElement('div');
    wrap.id = 'dlProgress';
    wrap.className = 'dl-progress';
    wrap.innerHTML = `
      <div class="dl-ring-wrap">
        <svg class="dl-ring" viewBox="0 0 36 36">
          <circle class="dl-ring-bg" cx="18" cy="18" r="15.9"></circle>
          <circle class="dl-ring-fg" cx="18" cy="18" r="15.9"></circle>
        </svg>
        <span class="dl-ring-text">0%</span>
        <button class="dl-cancel" onclick="cancelDownload()" title="Отменить загрузку">×</button>
      </div>
      <div class="dl-label">Подготовка…</div>`;
    document.body.appendChild(wrap);
  }
  wrap.dataset.id = downloadId;
  wrap.classList.add('show');
  updateDlRing({ status: 'starting', percent: 0, detail: 'Подготовка…' });
}

function updateDlRing(s) {
  const wrap = document.getElementById('dlProgress');
  if (!wrap) return;
  const p = Math.min(100, Math.max(0, Math.round(s.percent || 0)));
  const fg = wrap.querySelector('.dl-ring-fg');
  const C = 2 * Math.PI * 15.9;
  if (fg) fg.style.strokeDashoffset = C * (1 - p / 100);
  const t = wrap.querySelector('.dl-ring-text');
  if (t) t.textContent = p + '%';
  const label = wrap.querySelector('.dl-label');
  if (label) label.textContent = s.detail || (s.status === 'done' ? 'Готово' : 'Скачивание…');
}

async function cancelDownload() {
  const wrap = document.getElementById('dlProgress');
  const id = wrap && wrap.dataset.id;
  if (!id) return;
  try {
    await fetch('/api/web/download/cancel/' + id, { method: 'POST' });
  } catch (e) { /* сервер сам уберёт кольцо через poll */ }
}

function hideDlProgress() {
  const wrap = document.getElementById('dlProgress');
  if (wrap) wrap.remove();
}

// ===== ДУБЛИКАТЫ =====
let dupeGroups = [];

async function loadDuplicates() {
  const el = document.getElementById('dupesList');
  if (!el) return;
  el.innerHTML = '<div class="web-loading">Поиск дубликатов…</div>';
  try {
    const res = await fetch('/api/duplicates');
    if (!res.ok) throw new Error('Не удалось получить список дубликатов');
    renderDupes((await res.json()).groups || []);
  } catch (e) {
    el.innerHTML = '<p class="web-error">' + escapeHtml(e.message) + '</p>';
  }
}

function renderDupes(groups) {
  const el = document.getElementById('dupesList');
  dupeGroups = groups;
  if (!groups.length) {
    el.innerHTML = '<p class="dupes-empty">Дубликаты не найдены</p>';
    return;
  }
  el.innerHTML = groups.map((g, gi) => `
    <div class="dupe-group">
      <div class="dupe-group-header">
        <div class="dupe-group-titles">
          <span class="dupe-group-title">${escapeHtml(g.artist || 'Неизвестный')} — ${escapeHtml(g.title)}</span>
          <span class="dupe-group-count">${g.count} копии</span>
        </div>
      </div>
      <div class="dupe-members">
        ${g.members.map((m, mi) => `
          <div class="dupe-member ${mi === 0 ? 'dupe-member-best' : ''}">
            <button class="web-preview-btn" data-path="${attr(m.path)}" onclick="playTrackFromDupes(this.dataset.path)" title="Прослушать">${icon('play')}</button>
            <div class="dupe-member-info">
              <div class="dupe-member-top">
                <div class="dupe-member-title" data-path="${attr(m.path)}" onclick="openNowPanel(this.dataset.path)" title="Показать информацию">${escapeHtml(m.title || m.filename || 'Без названия')}</div>
                ${mi === 0 ? '<span class="dupe-best-badge">Лучшая</span>' : ''}
              </div>
              <div class="dupe-member-sub">${escapeHtml([m.album, m.folder, formatTime(m.duration), Math.max(1, Math.round(m.size_kb / 1024)) + ' МБ'].filter(Boolean).join(' · '))}</div>
              ${m.playlists.length ? '<div class="dupe-member-plays">Плейлисты: ' + m.playlists.map(p => escapeHtml(p)).join(', ') + '</div>' : ''}
            </div>
            <div class="dupe-actions">
              ${isAdmin() ? `<button class="btn dupe-keep" onclick="keepDuplicate(${gi}, ${mi})">Оставить</button>
              <button class="btn btn-danger dupe-trash" data-path="${attr(m.path)}" onclick="trashDuplicate(this.dataset.path)">В корзину</button>` : ''}
            </div>
          </div>`).join('')}
      </div>
    </div>`).join('');
  updateDupesPreviewButtons();
}

async function playTrackFromDupes(path) {
  if (state.currentTrack && path === state.currentTrack.path && audio.src) {
    togglePlay();
    return;
  }
  const t = state.tracks.find(x => x.path === path) ||
            (state.currentList.find(x => x.path === path)) || null;
  if (t) { playQueueSingle(t); return; }
  const fetched = await fetchTrackByPath(path);
  if (fetched) { playQueueSingle(fetched); return; }
  showToast('Трек недоступен', 'error');
}

function bestPathFor(path) {
  for (const g of dupeGroups) {
    if (g.members.some(m => m.path === path)) return g.members[0].path;
  }
  return null;
}

function trashDuplicate(path) {
  const replaceWith = bestPathFor(path);
  showUndoNotification('Переместить в Корзину…', async () => {
    try {
      const res = await fetch('/api/track/' + encodeURIComponent(path) + '/trash', {
        method: 'POST',
        headers: replaceWith ? { 'Content-Type': 'application/json' } : undefined,
        body: replaceWith ? JSON.stringify({ replace_with: replaceWith }) : undefined
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Не удалось удалить');
      }
      showToast('Перемещено в Корзину');
      libraryVersion = null;
      await reloadAfterLibrary();
      loadDuplicates();
    } catch (e) {
      showToast('Ошибка: ' + e.message, 'error');
    }
  });
}

async function keepDuplicate(gi, mi) {
  const g = dupeGroups[gi];
  if (!g) return;
  const keep = g.members[mi];
  if (!keep) return;
  const rest = g.members.filter((_, i) => i !== mi);
  if (!rest.length) return;
  showUndoNotification(`Оставить «${g.title}»? Удалить ${rest.length} копий…`, async () => {
    let ok = 0, fail = 0;
    for (const m of rest) {
      try {
        const res = await fetch('/api/track/' + encodeURIComponent(m.path) + '/trash', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ replace_with: keep.path })
        });
        if (res.ok) ok++; else fail++;
      } catch (e) { fail++; }
    }
    showToast(`Удалено копий: ${ok}${fail ? ` · ошибок: ${fail}` : ''}`);
    libraryVersion = null;
    await reloadAfterLibrary();
    loadDuplicates();
  });
}

// ===== QUEUE =====
function toggleQueue() {
  const panel = document.getElementById('queuePanel');
  panel.classList.toggle('open');

  if (panel.classList.contains('open')) renderQueue();
}

function renderQueue() {
  const el = document.getElementById('queueList');
  const start = Math.max(0, state.currentIndex);
  const upcoming = state.queue.slice(start);
  if (!upcoming.length) {
    el.innerHTML = '<div style="color:var(--text-muted);padding:24px;text-align:center;">Очередь пуста</div>';
    return;
  }
  const MAX_QUEUE_ROWS = 150;
  const limited = upcoming.length > MAX_QUEUE_ROWS;
  const shown = limited ? upcoming.slice(0, MAX_QUEUE_ROWS) : upcoming;
  el.innerHTML = shown.map((t, i) => `
    <div class="queue-item ${i === 0 && state.currentIndex >= 0 ? 'active' : ''}" onclick="playFromQueue(${start + i})">
      <span class="queue-num">${i + 1}</span>
      <div class="queue-info">
        <div class="queue-title">${escapeHtml(t.title || t.filename)}</div>
        <div class="queue-artist">${escapeHtml(t.artist || 'Неизвестный')}</div>
      </div>
    </div>
  `).join('');
  if (limited) {
    const more = upcoming.length - MAX_QUEUE_ROWS;
    el.innerHTML += `<div style="color:var(--text-muted);padding:12px 16px;text-align:center;">… ещё ${more} треков в очереди</div>`;
  }
}

function playFromQueue(index) {
  state.currentIndex = index;
  playCurrent();
}

// ===== CONTEXT MENU =====
const trackPlaylistMembership = {};
let pendingMovePath = null;

async function moveTrackNow(path) {
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(path) + '/move', { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Не удалось переместить');
    }
    showToast('Трек перемещён в библиотеку');
    libraryVersion = null;
    await reloadAfterLibrary();
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
    if (pendingMovePath === path) pendingMovePath = null;
  }
}

function trashTrackFromMenu(path) {
  closeContextMenu();
  showUndoNotification('Переместить в Корзину…', async () => {
    try {
      const res = await fetch('/api/track/' + encodeURIComponent(path) + '/trash', { method: 'POST' });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Не удалось удалить');
      }
      showToast('Перемещено в Корзину');
      libraryVersion = null;
      await reloadAfterLibrary();
    } catch (e) {
      showToast('Ошибка: ' + e.message, 'error');
    }
  });
}

function showTrackContext(e, path) {
  e.preventDefault();
  e.stopPropagation();
  const menu = document.getElementById('contextMenu');
  const inPlaylist = state.currentView === 'playlist' && currentPlaylistId;
  const dp = attr(path);
  const trk = state.tracks.find(t => t.path === path)
    || (state.currentList.find(t => t.path === path)) || null;

  let html = `
    <div class="context-menu-item" data-cpath="${dp}" onclick="addToQueue(this.dataset.cpath)">${icon('playlist_add')} Добавить в очередь</div>
    <div class="context-menu-item" data-cpath="${dp}" onclick="copyTrackLink(this.dataset.cpath)">${icon('link')} Копировать ссылку</div>
  `;
  if (inPlaylist) {
    html += `<div class="context-menu-sep"></div>
      <div class="context-menu-item context-menu-danger" data-cpath="${dp}" onclick="removeFromCurrentPlaylist(this.dataset.cpath)">${icon('close')} Удалить из плейлиста</div>`;
  }
  html += `<div class="context-menu-sep"></div>
    ${isAdmin() ? `<div class="context-menu-item context-menu-danger" data-cpath="${dp}" onclick="trashTrackFromMenu(this.dataset.cpath)">${icon('trash')} В корзину</div>
    <div class="context-menu-sep"></div>` : ''}
    <div class="context-menu-item has-submenu">${icon('playlist_add')} Добавить в плейлист <span class="context-menu-caret">${icon('chevron_right')}</span>
      <div class="context-submenu" id="contextPlaylistSubmenu"></div>
    </div>`;

  menu.innerHTML = html;
  menu.style.display = 'block';
  const mw = menu.offsetWidth || 220;
  const mh = menu.offsetHeight || 200;
  menu.style.left = Math.min(e.clientX, window.innerWidth - mw - 8) + 'px';
  menu.style.top = Math.min(e.clientY, window.innerHeight - mh - 8) + 'px';

  renderPlaylistSubmenu(path, trk);
}

async function renderPlaylistSubmenu(path, trk) {
  const sub = document.getElementById('contextPlaylistSubmenu');
  if (!sub) return;
  sub.innerHTML = '<div class="context-menu-empty">Загрузка…</div>';

  let memberSet = new Set();
  try {
    const res = await fetch('/api/track/' + encodeURIComponent(path) + '/playlists');
    if (res.ok) {
      const data = await res.json();
      memberSet = new Set(data.playlist_ids || []);
    }
  } catch (e) {}
  trackPlaylistMembership[path] = memberSet;

  if (!userPlaylists.length) {
    sub.innerHTML = `<div class="context-menu-empty">Нет плейлистов</div>
      <div class="context-menu-item" onclick="createPlaylist()">${icon('playlist_add')} Создать плейлист</div>`;
    return;
  }

  sub.innerHTML = userPlaylists.map(p => {
    const native = !!(trk && p.is_folder && trk.folder === p.folder);
    const inPl = native || memberSet.has(p.id);
    return `<div class="context-menu-item context-submenu-item${inPl ? ' in-playlist' : ''}" data-cpath="${attr(path)}" onclick="togglePlaylistTrack(this.dataset.cpath, ${p.id})">${icon('queue')} ${escapeHtml(p.name)}
      <span class="context-menu-badge in">${icon('check')} в плейлисте</span>
      <span class="context-menu-badge out">${icon('trash')} удалить</span>
    </div>`;
  }).join('');
}

async function togglePlaylistTrack(path, pid) {
  const memberSet = trackPlaylistMembership[path] || new Set();
  const pl = userPlaylists.find(p => p.id === pid);
  const trk = state.tracks.find(t => t.path === path) || null;
  const native = !!(pl && pl.is_folder && trk && trk.folder === pl.folder);
  if (memberSet.has(pid) || native) {
    await removeTrackFromPlaylistByPath(path, pid);
  } else {
    await addTrackToPlaylist(path, pid);
  }
}

async function removeTrackFromPlaylistByPath(path, pid) {
  closeContextMenu();
  const pl = userPlaylists.find(p => p.id === pid);
  const trk = state.currentList.find(t => t.path === path)
    || state.tracks.find(t => t.path === path)
    || null;
  const isNative = !!(pl && pl.is_folder && trk && trk.folder === pl.folder);

  if (!isNative) {
    const isOpen = state.currentView === 'playlist' && currentPlaylistId === pid;
    const idx = isOpen ? state.currentList.findIndex(t => t.path === path) : -1;
    if (idx >= 0) {
      state.currentList.splice(idx, 1);
      renderPlaylistList();
      renderPlaylistSubtitle();
    }
    if (pl && !pl.is_folder) {
      pl.track_count = Math.max(0, (pl.track_count || 1) - 1);
      renderPlaylists();
    }
  }

  const doDelete = async () => {
    try {
      const res = await fetch(`/api/playlists/${pid}/tracks/${encodeURIComponent(path)}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Ошибка удаления');
      showToast(isNative ? 'Убрано из плейлиста, файл в корне библиотеки' : 'Удалено из плейлиста');
      await rollbackPlaylistState(pid);
    } catch (e) {
      showToast('Ошибка: ' + e.message, 'error');
      await rollbackPlaylistState(pid);
    }
  };

  if (isNative) {
    if (state.currentTrack && state.currentTrack.path === path) {
      pendingMovePath = path;
      showToast('Переместится в библиотеку после следующего трека');
      return;
    }
    showUndoNotification('Переместить в библиотеку…', doDelete);
  } else {
    doDelete();
  }
}

function closeContextMenu() {
  document.getElementById('contextMenu').style.display = 'none';
}

let pendingPlaylistDelete = null;

function showPlaylistContext(e, p) {
  e.preventDefault();
  e.stopPropagation();
  const menu = document.getElementById('contextMenu');
  let html = `<div class="context-menu-item" data-cpath="${attr(p.name)}" onclick="closeContextMenu();switchView('playlist', ${p.id})">${icon('queue')} Открыть</div>
    <div class="context-menu-sep"></div>
    <div class="context-menu-item context-menu-danger" data-cpath="${attr(p.name)}" onclick="openPlaylistDelete()">${icon('trash')} Удалить</div>`;
  menu.innerHTML = html;
  pendingPlaylistDelete = p;
  menu.style.display = 'block';
  const mw = menu.offsetWidth || 220;
  const mh = menu.offsetHeight || 120;
  menu.style.left = Math.min(e.clientX, window.innerWidth - mw - 8) + 'px';
  menu.style.top = Math.min(e.clientY, window.innerHeight - mh - 8) + 'px';
}

function openPlaylistDelete() {
  if (!pendingPlaylistDelete) return;
  closeContextMenu();
  const p = pendingPlaylistDelete;
  document.getElementById('playlistDeleteTitle').textContent = 'Удалить плейлист «' + p.name + '»';
  const fileOpts = document.getElementById('playlistDeleteFileOptions');
  fileOpts.style.display = p.is_folder ? '' : 'none';
  document.getElementById('playlistDeleteHint').textContent = p.is_folder
    ? 'Треки альбома — физические файлы в папке библиотеки. Что сделать с ними?'
    : 'Треки останутся в библиотеке.';
  document.querySelector('input[name="playlistDeleteMode"][value="only"]').checked = true;
  document.getElementById('playlistDeleteModal').classList.remove('hidden');
}

function closePlaylistDelete() {
  document.getElementById('playlistDeleteModal').classList.add('hidden');
  pendingPlaylistDelete = null;
}

async function submitPlaylistDelete() {
  if (!pendingPlaylistDelete) return;
  const p = pendingPlaylistDelete;
  let mode = 'playlist';
  if (p.is_folder) {
    mode = document.querySelector('input[name="playlistDeleteMode"]:checked').value;
    if (mode === 'with_tracks') {
      if (!confirm(`Удалить плейлист «${p.name}» вместе с треками? Файлы переместятся в Корзину.`)) return;
    }
  }
  const btn = document.getElementById('playlistDeleteConfirmBtn');
  btn.disabled = true;
  try {
    const res = await fetch('/api/playlists/' + p.id, {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Не удалось удалить плейлист');
    closePlaylistDelete();
    if (state.currentView === 'playlist' && currentPlaylistId === p.id) {
      currentPlaylistId = null;
      state.currentView = 'playlists';
    }
    const msg = p.is_folder
      ? (mode === 'with_tracks'
          ? `Плейлист удалён (${data.count} треков в Корзине)`
          : `Плейлист удалён (${data.count} треков в корне библиотеки)`)
      : 'Плейлист удалён';
    showToast(msg);
    libraryVersion = null;
    await reloadAfterLibrary();
  } catch (e) {
    showToast('Ошибка: ' + e.message, 'error');
  } finally {
    btn.disabled = false;
  }
}

async function addToQueue(path) {
  const track = state.tracks.find(t => t.path === path)
    || (state.currentList.find(t => t.path === path)) || null;
  if (track) {
    state.queue.push(track);
    showToast('Добавлено в очередь');
  } else {
    const fetched = await fetchTrackByPath(path);
    if (fetched) {
      state.queue.push(fetched);
      showToast('Добавлено в очередь');
    }
  }
  document.getElementById('contextMenu').style.display = 'none';
}

function copyTrackLink(path) {
  navigator.clipboard.writeText(window.location.origin + '/api/stream/' + encodeURIComponent(path));
  showToast('Ссылка скопирована');
  document.getElementById('contextMenu').style.display = 'none';
}

document.addEventListener('contextmenu', (e) => {
  const item = e.target.closest('.track-item');
  if (item && item.dataset.path) {
    showTrackContext(e, item.dataset.path);
    return;
  }
  const card = e.target.closest('#playlistsGrid .card[data-playlist-id]');
  if (card) {
    const p = userPlaylists.find(x => String(x.id) === String(card.dataset.playlistId));
    if (p) showPlaylistContext(e, p);
    return;
  }
  const nav = e.target.closest('.nav-item[data-view="playlist"]');
  if (nav && nav.dataset.playlistId) {
    const p = userPlaylists.find(x => String(x.id) === String(nav.dataset.playlistId));
    if (p) showPlaylistContext(e, p);
  }
});

document.addEventListener('click', (e) => {
  if (!e.target.closest('#contextMenu')) {
    document.getElementById('contextMenu').style.display = 'none';
  }
});

document.addEventListener('click', (e) => {
  const artistEl = e.target.closest('.artist-link[data-artist]');
  if (artistEl && artistEl.dataset.artist) {
    e.preventDefault();
    openArtistPage(artistEl.dataset.artist);
    return;
  }
  const albumEl = e.target.closest('.search-album-row[data-album]');
  if (albumEl && albumEl.dataset.album) {
    openSearchAlbum(albumEl.dataset.artist, albumEl.dataset.album);
    return;
  }
  const folderEl = e.target.closest('[data-folder]');
  if (folderEl) {
    switchView('folder', folderEl.dataset.folder);
    return;
  }
  const playlistEl = e.target.closest('[data-playlist-id]');
  if (playlistEl) {
    switchView('playlist', playlistEl.dataset.playlistId);
    return;
  }
  const playEl = e.target.closest('[data-play]');
  if (playEl) {
    const inPanel = !!playEl.closest('.now-panel');
    let list = null;
    if (playEl.closest('#tab-album')) list = nowAlbumTracks;
    else if (playEl.closest('#tab-artist')) list = nowArtistTracks;
    else if (playEl.closest('#tab-recs')) list = nowRecs;
    playByPath(playEl.dataset.play, list, inPanel ? { keepPanel: true } : undefined);
  }
});

// ===== AUDIO EVENTS =====
audio.addEventListener('seeking', () => {
  if (nowLyrics && nowLyrics.synced && nowLyrics.lines && nowLyrics.lines.length &&
      state.currentTrack && nowTrack && state.currentTrack.path === nowTrack.path) {
    lyricsSeekPending = true;
  }
});

audio.addEventListener('timeupdate', () => {
  if (!audio.duration) return;
  if (timelineDrags) return;
  const pct = (audio.currentTime / audio.duration) * 100;
  document.getElementById('progressFill').style.width = pct + '%';
  document.getElementById('currentTime').textContent = formatTime(audio.currentTime);
  document.getElementById('totalTime').textContent = formatTime(audio.duration);
  updateLmPlayerUI();
  if (nowLyrics && nowLyrics.synced) updateLyricsHighlight();
});

audio.addEventListener('ended', () => {
  if (state.currentTrack && state.currentTrack.isWeb) {
    resetWebPreviewButtons();
    state.isPlaying = false;
    updatePlayIcons();
    updateMediaSession();
    updateCoverState();
    updateTrackCoverStates();
    refreshSelTrackStates();
    return;
  }
  if (state.repeat === 'one') {
    audio.currentTime = 0;
    audio.play();
  } else {
    playNext();
  }
});

audio.addEventListener('error', () => {
  showToast('Ошибка воспроизведения', 'error');
  state.isPlaying = false;
  updateMediaSession();
  updateCoverState();
  updateTrackCoverStates();
  refreshSelTrackStates();
});

audio.addEventListener('play', () => {
  state.isPlaying = true;
  updateMediaSession();
  updateCoverState();
  updateTrackCoverStates();
  refreshSelTrackStates();
});
audio.addEventListener('pause', () => {
  state.isPlaying = false;
  updateMediaSession();
  updateCoverState();
  updateTrackCoverStates();
  refreshSelTrackStates();
});

// ===== TIMELINE DRAG (seek на отпускание + плашка времени) =====
const progressBarEl = document.getElementById('progressBar');
const progressFillEl = document.getElementById('progressFill');
const seekTipEl = document.getElementById('seekTip');
let timelineDrags = 0;

function attachSeeker(bar, fill, tip) {
  if (!bar || !fill) return { isSeeking: () => false };
  let seeking = false;
  const getPct = (e) => {
    const rect = bar.getBoundingClientRect();
    if (!rect.width) return 0;
    return Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  };
  const showTip = (pct) => {
    if (!tip) return;
    const rect = bar.getBoundingClientRect();
    const half = 26;
    const left = Math.max(half, Math.min(rect.width - half, pct * rect.width));
    tip.style.left = left + 'px';
    tip.textContent = formatTime(pct * (audio.duration || 0));
    tip.style.display = 'block';
  };
  const update = (pct) => {
    fill.style.width = (pct * 100) + '%';
    showTip(pct);
  };
  bar.addEventListener('pointerdown', (e) => {
    if (!audio.duration) return;
    seeking = true;
    timelineDrags++;
    bar.classList.add('dragging');
    try { bar.setPointerCapture(e.pointerId); } catch (err) {}
    update(getPct(e));
  });
  bar.addEventListener('pointermove', (e) => {
    if (!seeking) return;
    update(getPct(e));
  });
  const stop = (e) => {
    if (!seeking) return;
    const pct = getPct(e);
    seeking = false;
    timelineDrags = Math.max(0, timelineDrags - 1);
    bar.classList.remove('dragging');
    if (tip) tip.style.display = 'none';
    if (audio.duration) audio.currentTime = pct * audio.duration;
  };
  bar.addEventListener('pointerup', stop);
  bar.addEventListener('pointercancel', () => {
    seeking = false;
    timelineDrags = Math.max(0, timelineDrags - 1);
    bar.classList.remove('dragging');
    if (tip) tip.style.display = 'none';
  });
  return { isSeeking: () => seeking };
}

attachSeeker(progressBarEl, progressFillEl, seekTipEl);

// ===== LYRICS MODAL MINI-PLAYER =====
const lmProgressBarEl = document.getElementById('lmProgressBar');
const lmProgressFillEl = document.getElementById('lmProgressFill');
const lmSeekTipEl = document.getElementById('lmSeekTip');
const lmCurTimeEl = document.getElementById('lmCurTime');
const lmDurTimeEl = document.getElementById('lmDurTime');

attachSeeker(lmProgressBarEl, lmProgressFillEl, lmSeekTipEl);

function updateLmPlayerUI() {
  const dur = audio.duration || 0;
  const cur = audio.currentTime || 0;
  if (lmDurTimeEl) lmDurTimeEl.textContent = formatTime(dur);
  if (lmCurTimeEl) lmCurTimeEl.textContent = formatTime(cur);
  const pct = dur ? (cur / dur) * 100 : 0;
  if (lmProgressFillEl) lmProgressFillEl.style.width = pct + '%';
}

// ===== LYRICS MODAL SHORTCUTS =====
const lmTextEl = document.getElementById('lmText');
if (lmTextEl) {
  lmTextEl.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && (e.key === 'Enter' || e.key === 's' || e.key === 'S')) {
      e.preventDefault();
      saveLyricsModal();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      closeLyricsModal();
    }
  });
  lmTextEl.addEventListener('input', () => {
    updateLmHighlight();
    lmTextVersion++;
    if (lmInputTimer) clearTimeout(lmInputTimer);
    lmInputTimer = setTimeout(() => renderLmSync(), 250);
  });
  lmTextEl.addEventListener('scroll', () => {
    const mirror = document.getElementById('lmCodeMirror');
    if (mirror) { mirror.scrollTop = lmTextEl.scrollTop; mirror.scrollLeft = lmTextEl.scrollLeft; }
  });
  updateLmHighlight();
}
window.addEventListener('resize', () => updateLmHighlight());
initLmResize();

// ===== TOASTS =====
function showToast(msg, type = '') {
  const container = document.getElementById('toasts');
  const toast = document.createElement('div');
  toast.className = 'toast ' + type;
  toast.textContent = msg;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 3000);
}

let undoIdCounter = 0;

function showUndoNotification(msg, onCommit, duration = 6000) {
  const container = document.getElementById('toasts');
  const toast = document.createElement('div');
  toast.className = 'undo-toast';
  const uid = 'undo_' + (++undoIdCounter);
  toast.innerHTML =
    '<div class="undo-fill" id="' + uid + '_fill"></div>' +
    '<span class="undo-msg">' + escapeHtml(msg) + '</span>' +
    '<button class="undo-btn" id="' + uid + '_btn">Отмена</button>';
  container.appendChild(toast);

  const start = Date.now();
  const fill = document.getElementById(uid + '_fill');
  const btn = document.getElementById(uid + '_btn');

  function animate() {
    const elapsed = Date.now() - start;
    const pct = Math.min(100, (elapsed / duration) * 100);
    if (fill) fill.style.width = pct + '%';
    if (elapsed < duration) {
      requestAnimationFrame(animate);
    } else {
      commit();
    }
  }

  let cancelled = false;
  function cancel() {
    if (cancelled) return;
    cancelled = true;
    toast.classList.add('hiding');
    setTimeout(() => toast.remove(), 250);
  }
  function commit() {
    if (cancelled) return;
    cancelled = true;
    toast.remove();
    onCommit();
  }

  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    cancel();
  });
  toast.addEventListener('click', (e) => {
    if (e.target !== btn) cancel();
  });
  requestAnimationFrame(animate);
}

// ===== KEYBOARD SHORTCUTS =====
document.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') {
    if (!e.key.startsWith('Media') && e.key !== 'MediaStop') return;
  }

  switch (e.key) {
    case 'MediaPlayPause': e.preventDefault(); togglePlay(); return;
    case 'MediaTrackNext': e.preventDefault(); if (state.queue.length) playNext(); return;
    case 'MediaTrackPrevious': e.preventDefault(); playPrev(); return;
    case 'MediaStop': e.preventDefault(); stopPlayback(); return;
  }

  switch (e.code) {
    case 'Space': e.preventDefault(); togglePlay(); break;
    case 'ArrowRight': if (state.queue.length) playNext(); break;
    case 'ArrowLeft': playPrev(); break;
    case 'KeyM': toggleMute(); break;
    case 'KeyS': toggleShuffle(); break;
    case 'KeyR': toggleRepeat(); break;
    case 'Escape':
      if (!document.getElementById('lyricsModal').classList.contains('hidden')) {
        closeLyricsModal();
        break;
      }
      if (!document.getElementById('nowPanel').classList.contains('closed')) {
        document.getElementById('nowPanel').classList.add('closed');
      }
      if (document.getElementById('queuePanel').classList.contains('open')) {
        document.getElementById('queuePanel').classList.remove('open');
      }
      break;
  }
});

// ===== MEDIA SESSION API =====
function initMediaSession() {
  if (!('mediaSession' in navigator)) return;
  const ms = navigator.mediaSession;
  ms.setActionHandler('play', () => togglePlay());
  ms.setActionHandler('pause', () => togglePlay());
  ms.setActionHandler('previoustrack', () => playPrev());
  ms.setActionHandler('nexttrack', () => { if (state.queue.length) playNext(); });
  ms.setActionHandler('stop', () => stopPlayback());
}

function updateMediaSession() {
  if (!('mediaSession' in navigator)) return;
  const t = state.currentTrack;
  if (!t) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: t.title || t.filename || '',
    artist: t.artist || '',
    album: t.album || ''
  });
  navigator.mediaSession.playbackState = state.isPlaying ? 'playing' : 'paused';
}

function stopPlayback() {
  audio.pause();
  audio.currentTime = 0;
  state.isPlaying = false;
  updatePlayIcons();
  resetWebPreviewButtons();
  updateMediaSession();
  updateCoverState();
}
