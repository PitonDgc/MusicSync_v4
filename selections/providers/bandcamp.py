"""Bandcamp: поиск альбомов/треков через поисковые движки.

bandcamp.com/search защищён JS-челленджем, поэтому discovery идёт через
DuckDuckGo (html-версия). Сами страницы альбомов/треков доступны без
защиты и скачиваются нативно через yt-dlp (webdl).
"""
import html
import re
import urllib.parse
import urllib.request

from . import http

_DDG = "https://html.duckduckgo.com/html/"

# https?://<artist>.bandcamp.com/{album|track}/<slug>
_BC_URL = re.compile(
    r"https?://[a-z0-9]+\.bandcamp\.com/(?:album|track)/[a-z0-9_-]+",
    re.IGNORECASE,
)


def _ddg(query, limit):
    """Ищет в DDG html, возвращает до limit url результатов.

    DDG может разово вернуть пусто (rate-limit) — делаем один повтор."""
    for attempt in range(2):
        try:
            url = _DDG + "?" + urllib.parse.urlencode({"q": query})
            req = urllib.request.Request(url, headers={"User-Agent": http.BROWSER_UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                page = r.read().decode("utf-8", "replace")
        except Exception:
            return []
        out = []
        for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"', page):
            href = html.unescape(m.group(1))
            uddg = re.search(r"[?&]uddg=([^&]+)", href)
            url = urllib.parse.unquote(uddg.group(1)) if uddg else href
            out.append(url)
            if len(out) >= limit:
                break
        if out:
            return out
    return []


def _bandcamp_urls(urls, limit):
    seen = set()
    out = []
    for u in urls:
        m = _BC_URL.search(u or "")
        if not m:
            continue
        cand = m.group(0)
        if cand in seen:
            continue
        seen.add(cand)
        out.append(cand)
        if len(out) >= limit:
            break
    return out


def search_album(artist, title, limit=4):
    """Возвращает URL альбомов Bandcamp по исполнителю и названию."""
    q = f'site:bandcamp.com "{artist}" "{title}" album'.strip()
    try:
        return _bandcamp_urls(_ddg(q, limit * 3), limit)
    except Exception:
        return []


def search_track(artist, title, limit=3):
    """Возвращает URL одиночных треков Bandcamp по исполнителю и названию."""
    q = f'site:bandcamp.com "{artist}" "{title}" track'.strip()
    try:
        urls = _bandcamp_urls(_ddg(q, limit * 3), limit)
    except Exception:
        return []
    tracks = [u for u in urls if "/track/" in u]
    return tracks[:limit]
