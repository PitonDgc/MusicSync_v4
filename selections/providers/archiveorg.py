"""Archive.org: поиск полных аудиофайлов через advancedsearch API.

Сам архив доступен без JS-защиты, файлы скачиваются нативно через yt-dlp
(webdl). Покрывает редкие/живые записи и репертуар в открытом доступе.
"""
import json
import re
import urllib.parse
import urllib.request

from . import http

_EXCLUDE_SUFFIXES = (".txt", ".xml", ".gif", ".jpg", ".jpeg", ".png", ".pdf", ".html")
_AUDIO_EXT = (".mp3", ".ogg", ".m4a", ".opus", ".flac")


def _fetch_json(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": http.BROWSER_UA})
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.load(r)
    except Exception:
        return None


def _norm(s):
    return re.sub(r"[\W_]+", "", (s or "").casefold())


def _parse_length(v):
    """Длительность в секундах. Archive.org отдаёт и целые секунды,
    и строки вида «MM:SS» / «HH:MM:SS»."""
    v = (v or "").strip()
    if not v:
        return 0
    if str(v).isdigit():
        return int(v)
    parts = str(v).split(":")
    try:
        secs = 0
        for p in parts:
            secs = secs * 60 + int(p)
        return secs
    except ValueError:
        return 0


def _matches(name, artist, title):
    """Имя файла должно содержать название (или, как минимум, исполнителя).
    Точный критерий отбраковывает полезные записи, т.к. в именах файлов
    часто нет обоих токенов. Длительность добивается проверкой в resolve_url."""
    n = _norm(name)
    if not n:
        return False
    at, tt = _norm(artist), _norm(title)
    if tt and tt in n:
        return True
    return bool(at and at in n)


def search_track(artist, title, limit=5):
    """Ищет item на archive.org (mediatype:audio) по исполнителю и названию.

    Возвращает список {url, title, duration, source} прямых аудиофайлов
    с совпадающими именами. Пустой список — при сбое."""
    if not artist or not title:
        return []
    q = '"%s" AND "%s" AND mediatype:audio' % (artist, title)
    params = urllib.parse.urlencode({
        "q": q, "fl[]": "identifier", "rows": limit, "output": "json",
    })
    data = _fetch_json("https://archive.org/advancedsearch.php?" + params)
    if not data:
        return []
    docs = (data.get("response") or {}).get("docs") or []
    out = []
    seen = set()
    for doc in docs:
        ident = doc.get("identifier")
        if not ident:
            continue
        meta = _fetch_json("https://archive.org/metadata/" + urllib.parse.quote(ident))
        if not meta:
            continue
        files = meta.get("files") or []
        for f in files:
            name = f.get("name") or ""
            if not name or name.lower().endswith(_EXCLUDE_SUFFIXES):
                continue
            if not name.lower().endswith(_AUDIO_EXT):
                continue
            if not _matches(name, artist, title):
                continue
            key = (ident, name)
            if key in seen:
                continue
            seen.add(key)
            full = "https://archive.org/download/%s/%s" % (
                urllib.parse.quote(ident), urllib.parse.quote(name))
            out.append({
                "url": full,
                "title": name,
                "duration": _parse_length(f.get("length")),
                "source": "Archive.org",
            })
            if len(out) >= limit:
                return out
    return out
