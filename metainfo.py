"""Поиск метаданных, обложек и текстов песен в интернете."""
import json
import re
import html
import urllib.parse
import urllib.request

import lyrics

USER_AGENT = "MusicSyncPlayer/1.0 (personal music player)"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _fetch_json(url, ua=USER_AGENT):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def _fetch_text(url, ua=USER_AGENT):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode("utf-8", "replace")


def download_image(url):
    """Скачивает изображение. Возвращает байты."""
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Referer": "https://music.apple.com",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def itunes_search(query, limit=25):
    """Поиск треков в iTunes. Возвращает список кандидатов с метаданными и обложкой."""
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
        "term": query,
        "media": "music",
        "entity": "song",
        "limit": limit,
    })
    data = _fetch_json(url)
    out = []
    for r in data.get("results", []):
        artwork = r.get("artworkUrl100") or ""
        artwork = re.sub(r"100x100bb", "600x600bb", artwork)
        out.append({
            "title": r.get("trackName") or "",
            "artist": r.get("artistName") or "",
            "album": r.get("collectionName") or "",
            "year": int((r.get("releaseDate") or "")[:4] or 0) if r.get("releaseDate") else 0,
            "track_no": int(r.get("trackNumber") or 0),
            "genre": r.get("primaryGenreName") or "",
            "artwork_url": artwork or "",
        })
    return out


def itunes_album_search(query, limit=15):
    """Поиск альбомов/обложек в iTunes. Возвращает
    [{collectionId, title, artist, year, artwork_url}]."""
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
        "term": query,
        "media": "music",
        "entity": "album",
        "limit": limit,
    })
    data = _fetch_json(url)
    out = []
    for r in data.get("results", []):
        artwork = r.get("artworkUrl100") or ""
        artwork = re.sub(r"100x100bb", "600x600bb", artwork)
        out.append({
            "collectionId": int(r.get("collectionId") or 0),
            "title": r.get("collectionName") or "",
            "artist": r.get("artistName") or "",
            "year": int((r.get("releaseDate") or "")[:4] or 0) if r.get("releaseDate") else 0,
            "artwork_url": artwork or "",
        })
    return out


def itunes_album_tracklist(collection_id):
    """Полный треклист альбома iTunes по collectionId через lookup.

    Возвращает [{title, artist, album, year, track_no, duration, artwork_url}]
    с полными длительностями (не превью). Пустой список — при сбое."""
    if not collection_id:
        return []
    try:
        url = "https://itunes.apple.com/lookup?" + urllib.parse.urlencode({
            "id": collection_id,
            "entity": "song",
        })
        data = _fetch_json(url)
        out = []
        for r in data.get("results", []):
            if r.get("wrapperType") != "track":
                continue
            artwork = r.get("artworkUrl100") or ""
            artwork = re.sub(r"100x100bb", "600x600bb", artwork)
            out.append({
                "title": r.get("trackName") or "",
                "artist": r.get("artistName") or "",
                "album": r.get("collectionName") or "",
                "year": int((r.get("releaseDate") or "")[:4] or 0) if r.get("releaseDate") else 0,
                "track_no": int(r.get("trackNumber") or 0),
                "duration": int((r.get("trackTimeMillis") or 0) / 1000),
                "artwork_url": artwork or "",
            })
        return out
    except Exception:
        return []


def itunes_artist_candidates(query, limit=15):
    """Поиск исполнителей в iTunes (entity=musicArtist).

    Возвращает [{name, image_url}]. Пустой список — при сбое."""
    try:
        url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
            "term": query,
            "media": "music",
            "entity": "musicArtist",
            "limit": limit,
        })
        data = _fetch_json(url)
        out = []
        for r in data.get("results", []):
            name = r.get("artistName") or ""
            if not name:
                continue
            artwork = r.get("artworkUrl100") or ""
            artwork = re.sub(r"100x100bb", "600x600bb", artwork)
            out.append({"name": name, "image_url": artwork or ""})
        return out
    except Exception:
        return []


def itunes_artist_top_tracks(artist_name, limit=30):
    """Топ-треки исполнителя iTunes по artistId (lookup + entity=song).

    Возвращает [{title, artist, album, year, track_no, duration, artwork_url}]
    с полными длительностями. Пустой список — при сбое."""
    if not artist_name:
        return []
    try:
        search = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
            "term": artist_name,
            "media": "music",
            "entity": "musicArtist",
            "limit": 1,
        })
        data = _fetch_json(search)
        artist = next((r for r in data.get("results", [])
                       if r.get("artistName")), None)
        if not artist:
            return []
        artist_id = artist.get("artistId")
        if not artist_id:
            return []
        url = "https://itunes.apple.com/lookup?" + urllib.parse.urlencode({
            "id": artist_id,
            "entity": "song",
            "limit": 200,
        })
        data = _fetch_json(url)
        out = []
        for r in data.get("results", []):
            if r.get("wrapperType") != "track":
                continue
            if r.get("artistId") != artist_id:
                continue
            artwork = r.get("artworkUrl100") or ""
            artwork = re.sub(r"100x100bb", "600x600bb", artwork)
            out.append({
                "title": r.get("trackName") or "",
                "artist": r.get("artistName") or "",
                "album": r.get("collectionName") or "",
                "year": int((r.get("releaseDate") or "")[:4] or 0) if r.get("releaseDate") else 0,
                "track_no": int(r.get("trackNumber") or 0),
                "duration": int((r.get("trackTimeMillis") or 0) / 1000),
                "artwork_url": artwork or "",
            })
        return out[:limit]
    except Exception:
        return []


def deezer_search(query, limit=25):
    """Поиск треков в Deezer (покрывает то, чего нет в iTunes, напр. русский рэп).
    Возвращает кандидатов в том же формате, что itunes_search."""
    url = "https://api.deezer.com/search?" + urllib.parse.urlencode({
        "q": query, "limit": limit,
    })
    data = _fetch_json(url)
    out = []
    for r in data.get("data", []):
        album = r.get("album") or {}
        art = r.get("artist") or {}
        out.append({
            "title": r.get("title") or "",
            "artist": art.get("name") or "",
            "album": album.get("title") or "",
            "year": int((album.get("release_date") or "")[:4] or 0) if album.get("release_date") else 0,
            "track_no": int(r.get("track_position") or 0),
            "genre": "",
            "artwork_url": album.get("cover_big") or "",
        })
    return out


def deezer_album_search(query, limit=15):
    """Поиск альбомов/обложек в Deezer."""
    url = "https://api.deezer.com/search/album?" + urllib.parse.urlencode({
        "q": query, "limit": limit,
    })
    data = _fetch_json(url)
    out = []
    for r in data.get("data", []):
        out.append({
            "title": r.get("title") or "",
            "artist": (r.get("artist") or {}).get("name") or "",
            "year": int((r.get("release_date") or "")[:4] or 0) if r.get("release_date") else 0,
            "artwork_url": r.get("cover_big") or "",
        })
    return out


def genius_search(query, limit=25):
    """Поиск треков в Genius (покрывает то, чего нет в iTunes/Deezer, напр. русский рэп).
    Возвращает кандидатов в том же формате, что itunes_search.
    Альбом, год и обложка дотягиваются с карточки песни api/songs/{id}."""
    url = "https://genius.com/api/search/multi?q=" + urllib.parse.quote(query)
    data = _fetch_json(url, ua=BROWSER_UA)
    cands = []
    seen = set()
    for sec in data.get("response", {}).get("sections", []):
        if sec.get("type") not in ("song", "top_hit"):
            continue
        for hit in sec.get("hits", []):
            r = hit.get("result") or {}
            gid = r.get("id")
            title = r.get("title") or ""
            artist = (r.get("primary_artist") or {}).get("name") or ""
            key = (artist + "|" + title).casefold()
            if not gid or not title or key in seen:
                continue
            seen.add(key)
            cands.append({
                "id": gid,
                "title": title,
                "artist": artist,
                "album": (r.get("album") or {}).get("name") or "",
                "year": r.get("release_date_for_display") or "",
                "artwork_url": r.get("song_art_image_url") or "",
            })
            if len(cands) >= limit:
                break
        if len(cands) >= limit:
            break
    enriched = 0
    out = []
    for c in cands:
        if (not (c["album"] and c["year"])) or not c["artwork_url"]:
            if enriched < 8:
                enriched += 1
                try:
                    song = (_fetch_json("https://genius.com/api/songs/%s" % c["id"], ua=BROWSER_UA)
                            .get("response", {}).get("song") or {})
                except Exception:
                    song = {}
                album = song.get("album") or {}
                if not c["album"]:
                    c["album"] = album.get("name") or ""
                if not c["artwork_url"]:
                    c["artwork_url"] = (album.get("cover_art_url") or song.get("song_art_image_url") or "")
                if not c["year"]:
                    rdc = song.get("release_date_components") or {}
                    c["year"] = (str(rdc.get("year") or "") if rdc.get("year")
                                 else (song.get("release_date_for_display") or ""))
        out.append({
            "title": c["title"],
            "artist": c["artist"],
            "album": c["album"],
            "year": _year_of(c["year"]),
            "track_no": 0,
            "genre": "",
            "artwork_url": c["artwork_url"] or "",
        })
    return out


def genius_album_search(query, limit=15):
    """Поиск обложек через Genius (обложка — арт альбома песни)."""
    return genius_search(query, limit=limit)


def _bing_image_search(query, limit=8):
    """Простой поиск по картинкам (Bing). Возвращает [{artist, artwork_url, source}]."""
    url = "https://www.bing.com/images/search?" + urllib.parse.urlencode({"q": query, "form": "HDRSC2"})
    text = _fetch_text(url, ua=BROWSER_UA)
    out = []
    seen = set()
    for m in re.finditer(r'\bm="([^"]{10,1500})"', text):
        chunk = m.group(1)
        mur = re.search(r'&quot;murl&quot;:&quot;(.*?)&quot;', chunk)
        if not mur:
            continue
        img = html.unescape(mur.group(1))
        if not img or not img.startswith("http"):
            continue
        if img in seen:
            continue
        seen.add(img)
        out.append({"artist": query, "year": 0, "artwork_url": img, "source": "Bing"})
        if len(out) >= limit:
            break
    return out


def _wikipedia_images(query, limit=4):
    """Ищет фотографии через страницы Википедии (ru + en). Возвращает [{artist, artwork_url, source}]."""
    out = []
    for lang in ("ru", "en"):
        try:
            url = ("https://%s.wikipedia.org/w/api.php?action=query&generator=search&gsrsearch=%s"
                   "&gsrnamespace=0&gsrlimit=4&prop=pageimages&piprop=thumbnail&pithumbsize=600&format=json&origin=*"
                   % (lang, urllib.parse.quote(query)))
            data = _fetch_json(url, ua=BROWSER_UA)
            pages = (data.get("query") or {}).get("pages") or {}
            for page in pages.values():
                thumb = (page.get("thumbnail") or {}).get("source")
                if thumb:
                    out.append({"artist": query, "year": 0, "artwork_url": thumb, "source": "Wikipedia"})
        except Exception as exc:
            print(f"[artist] wikipedia ({lang}) error: {exc}")
    return out


def _theaudiodb(query, limit=3):
    """TheAudioDB: официальные фото исполнителя. Возвращает [{artist, artwork_url, source}]."""
    out = []
    try:
        url = "https://www.theaudiodb.com/api/v1/json/2/search.php?" + urllib.parse.urlencode({"s": query})
        data = _fetch_json(url)
        artists = data.get("artists") or []
        for a in artists[:limit]:
            name = a.get("strArtist") or query
            for key in ("strArtistThumb", "strArtistFanart", "strArtistLogo"):
                img = a.get(key) or ""
                if img:
                    out.append({"artist": name, "year": 0, "artwork_url": img, "source": "TheAudioDB"})
    except Exception as exc:
        print(f"[artist] theaudiodb error: {exc}")
    return out


def artist_search(query, limit=15):
    """Поиск фотографий исполнителя в интернете (Deezer → iTunes → Genius → TheAudioDB → Wikipedia → Bing, параллельно).
    Возвращает [{title, artist, year, artwork_url, source}]."""
    def _deezer():
        url = "https://api.deezer.com/search/artist?" + urllib.parse.urlencode({"q": query, "limit": limit})
        data = _fetch_json(url)
        res = []
        for r in data.get("data", []):
            art = r.get("picture_xl") or r.get("picture_big") or ""
            if not art:
                continue
            res.append({
                "title": r.get("name") or query,
                "artist": r.get("name") or "",
                "year": 0,
                "artwork_url": art,
                "source": "Deezer",
            })
        return res

    def _itunes():
        url = "https://itunes.apple.com/search?" + urllib.parse.urlencode({
            "term": query, "media": "music", "entity": "musicArtist", "limit": limit,
        })
        data = _fetch_json(url)
        res = []
        for r in data.get("results", []):
            artwork = (r.get("artworkUrl100") or "")
            artwork = re.sub(r"100x100bb", "600x600bb", artwork)
            if not artwork:
                continue
            res.append({
                "title": r.get("artistName") or query,
                "artist": r.get("artistName") or "",
                "year": 0,
                "artwork_url": artwork,
                "source": "iTunes",
            })
        return res

    def _genius():
        url = "https://genius.com/api/artists/search?q=" + urllib.parse.quote(query)
        data = _fetch_json(url, ua=BROWSER_UA)
        res = []
        for hit in data.get("response", {}).get("sections", [{}])[0].get("hits", []):
            r = hit.get("result") or {}
            img = (r.get("image_url") or "").replace("?image_size=original", "?image_size=600x600x1")
            if not img or not r.get("name"):
                continue
            res.append({
                "title": r.get("name") or query,
                "artist": r.get("name") or "",
                "year": 0,
                "artwork_url": img,
                "source": "Genius",
            })
            if len(res) >= limit:
                break
        return res

    results = {}
    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {
                pool.submit(fn): name
                for name, fn in [
                    ("deezer", _deezer),
                    ("itunes", _itunes),
                    ("genius", _genius),
                    ("theaudiodb", lambda: _theaudiodb(query)),
                    ("wikipedia", lambda: _wikipedia_images(query)),
                    ("bing", lambda: _bing_image_search(query)),
                ]
            }
            for fut in futs:
                try:
                    results[futs[fut]] = fut.result()
                except Exception as exc:
                    print(f"[artist] {futs[fut]} error: {exc}")
    except Exception as exc:
        print(f"[artist] pool error: {exc}")
    order = ("deezer", "itunes", "genius", "theaudiodb", "wikipedia", "bing")
    seen = set()
    interleaved = []
    max_len = max(len(results.get(n, [])) for n in order) if results else 0
    for i in range(max_len):
        for n in order:
            src = results.get(n, [])
            if i < len(src):
                item = src[i]
                key = ((item.get("artist") or "").casefold(), item["artwork_url"])
                if key in seen:
                    continue
                seen.add(key)
                interleaved.append(item)
    return interleaved[:limit]


def _year_of(value):
    if isinstance(value, int):
        return value
    m = re.search(r"(?:19|20)\d{2}", str(value or ""))
    return int(m.group(0)) if m else 0


# ===== LYRICS =====

def lyrics_lookup(artist, title):
    """Ищет текст песни в нескольких источниках по очереди.
    Возвращает {"text": str, "source": str} или None."""
    variants = lyrics_variants(artist, title, max_variants=1)
    if not variants:
        return None
    v = variants[0]
    return {"text": v["text"], "source": v["source"]}


def lyrics_variants(artist, title, max_variants=6):
    """Собирает несколько вариантов текста из всех источников.

    Возвращает список {text, source, name, synced, lines}:
    - text — текст для редактора (обычный или сырой LRC при синхронизации);
    - synced — есть ли тайминги (LRC);
    - lines — [{time, text}] при synced=True.
    """
    if not artist or not title:
        return []
    cands = []

    def safe(fn, wrap=None):
        try:
            result = fn()
        except Exception:
            return []
        if not result:
            return []
        if wrap:
            result = wrap(result)
        return result if isinstance(result, list) else [result]

    def _wrap_ovh(text):
        return {"text": text, "source": "lyrics.ovh",
                "name": f"{artist} — {title}", "synced": False, "lines": []}

    cands.extend(safe(lambda: _lyrics_genius_variants(artist, title)))  # 1-я — rich-данные, берет всё на себя
    cands.extend(safe(lambda: _lyrics_lrclib_variants(artist, title)))  # 2-я — LRC/synced LRC
    cands.extend(safe(lambda: _lyrics_ovh(artist, title), _wrap_ovh))  # 3-я — простая обёртка

    seen = set()
    out = []
    for cand in cands:
        if cand["synced"] and cand["lines"]:
            norm = re.sub(r"[\W_]+", "", " ".join(l["text"] for l in cand["lines"]).casefold())
        else:
            norm = re.sub(r"[\W_]+", "", (cand["text"] or "").casefold())
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append(cand)
    return out


def _lyrics_ovh(artist, title):
    url = ("https://api.lyrics.ovh/v1/"
           + urllib.parse.quote(artist) + "/" + urllib.parse.quote(title))
    data = _fetch_json(url)
    text = (data.get("lyrics") or "").strip()
    if text and "Sorry, We couldn't find" not in text:
        return text
    return None


def _lyrics_lrclib_variants(artist, title, limit=2):
    """До limit вариантов из LRCLIB. Синхронный текст приоритетнее."""
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({
        "artist_name": artist,
        "track_name": title,
        "q": f"{artist} {title}",
    })
    data = _fetch_json(url)
    if not isinstance(data, list) or not data:
        return []
    ta, tt = artist.casefold(), title.casefold()
    picked = []
    for cand in data[:8]:
        a = (cand.get("artistName") or "").casefold()
        t = (cand.get("trackName") or "").casefold()
        if ta in a or a in ta or tt in t or t in tt:
            picked.append(cand)
    if not picked:
        picked = [data[0]]
    out = []
    for cand in picked[:limit]:
        name = (f"{(cand.get('artistName') or '')} — {(cand.get('trackName') or '')}"
                ).strip(" —")
        synced = (cand.get("syncedLyrics") or "").strip()
        plain = (cand.get("plainLyrics") or "").strip()
        if synced:
            out.append({"text": synced, "source": "lrclib", "name": name,
                        "synced": True, "lines": lyrics.parse_lrc(synced)})
        elif plain:
            out.append({"text": plain, "source": "lrclib", "name": name,
                        "synced": False, "lines": []})
    return out


def _js_unescape(s):
    s = re.sub(r'\\\\', "\x00", s)
    s = s.replace('\\"', '"').replace("\\'", "'").replace('\\/', '/')
    s = re.sub(r'\\n', '\n', s)
    s = re.sub(r'\\t', '\t', s)
    s = s.replace('\x00', '\\')
    s = re.sub(r'\\([^"\\/bfnrtu])', r'\1', s)
    return s


def _lyrics_genius_variants(artist, title, limit=2):

    """До limit вариантов из Genius (обычный текст, альбом — из detail).
    
    Fetch chain: search/multi → song page state.json → <div> scrape.
    First result should have full year, album, cover from song-detail.
    """
    query = f"{artist} {title}"
    url = "https://genius.com/api/search/multi?q=" + urllib.parse.quote(query)
    data = _fetch_json(url, ua=BROWSER_UA)
    ta, tt = artist.casefold(), title.casefold()
    out = []
    for sec in data.get("response", {}).get("sections", []):
        if sec.get("type") != "song":
            continue
        for hit in sec.get("hits", []):
            r = hit.get("result") or {}
            gid = r.get("id")
            title_hit = (r.get("title") or "").replace("\xa0", " ")
            full = (r.get("full_title") or "").replace("\xa0", " ").casefold()
            path = r.get("path")
            if not path or not gid or not (ta in full or tt in title_hit.casefold()):
                continue
            page = _fetch_text("https://genius.com" + path, ua=BROWSER_UA)
            text = None
            try:
                # State is embedded as: JSON.parse('{...escaped...}')
                marker = "__PRELOADED_STATE__ = JSON.parse('"
                start = page.find(marker)
                if start >= 0:
                    body_start = start + len(marker)
                    close = page.find("');", body_start)
                    if close > 0:
                        state = json.loads(_js_unescape(page[body_start:close]))
                        sp = state.get("songPage") or {}
                        ld = sp.get("lyricsData") or {}
                        html = ld.get("body") or {}
                        if isinstance(html, dict):
                            html = html.get("html")
                        if html:
                            text = _clean_lyrics_html(html)
            except Exception:
                text = None
            if not text:
                try:
                    parts = []
                    for dm in re.finditer(r'<div[^>]+data-lyrics-container="true"[^>]*>(.*?)</div>', page, re.S):
                        parts.append(dm.group(1))
                    if parts:
                        text = _clean_lyrics_html("\n".join(parts))
                except Exception:
                    text = None
            if text:
                text = re.sub(r"(?m)^\d+\s+Contributors?.*$", "", text).strip()
                if len(text) <= 40:  # If < 40 chars — treat as intro, discard
                    text = None
            if text:
                out.append({"text": text, "source": "genius",
                            "name": r.get("full_title") or path, "synced": False, "lines": []})
            if len(out) >= limit:
                return out
    return out


def _clean_lyrics_html(raw):
    text = re.sub(r"<br\s*/?>", "\n", raw)
    text = re.sub(r"</(p|div|h\d|section)>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    # Remove blank lines between lyric lines, but keep a blank line before
    # section markers like [Verse], [Chorus], [Bridge], etc.
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^\[[^\]]+\]$", line) and out:
            out.append("")
        out.append(line)
    return "\n".join(out).strip()
