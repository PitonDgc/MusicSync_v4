"""Каталог-провайдер на публичном API Deezer (без ключей).

Чарты, похожие исполнители, топ-треки, поиск альбомов и новинки.
"""
from typing import List, Optional

from .. import keys
from ..models import TrackCandidate, ArtistCandidate, AlbumCandidate
from . import http

BASE = "https://api.deezer.com"


def _get(path, params=None):
    url = BASE + path
    if params:
        url += "?" + http_quote(params)
    try:
        return http.fetch_json(url, timeout=15, retries=2)
    except Exception as exc:
        print(f"[selections] deezer {path}: {exc}")
        raise


def http_quote(params):
    import urllib.parse
    return urllib.parse.urlencode(params)


def _to_track(t, source="deezer"):
    artist = t.get("artist") or {}
    album = t.get("album") or {}
    title = (t.get("title") or "").strip()
    aname = (artist.get("name") or "").strip()
    if not title or not aname:
        return None
    release = t.get("release_date") or album.get("release_date") or ""
    cover = (
        album.get("cover_big") or album.get("cover_medium")
        or album.get("cover_small") or album.get("cover") or ""
    )
    return TrackCandidate(
        key=keys.track_key(aname, title),
        title=title,
        artist=aname,
        album=(album.get("title") or ""),
        duration=int(t.get("duration") or 0),
        year=int(release[:4]) if release and release[:4].isdigit() else None,
        cover_url=cover,
        popularity=float(t.get("rank") or 0) or None,
        deezer_id=t.get("id"),
        deezer_artist_id=artist.get("id"),
        preview_url=t.get("preview") or "",
        artist_key=keys.artist_key(aname),
        isrc=(t.get("isrc") or "").strip(),
        source=source,
    )


def _to_artist(a):
    name = (a.get("name") or "").strip()
    if not name:
        return None
    return ArtistCandidate(
        key=keys.artist_key(name),
        name=name,
        image_url=a.get("picture_xl") or a.get("picture_medium") or a.get("picture") or "",
        fans=a.get("nb_fan"),
        deezer_id=a.get("id"),
    )


def _to_album(a, tracks=None):
    artist = a.get("artist") or {}
    title = (a.get("title") or "").strip()
    aname = (artist.get("name") or "").strip()
    if not title or not aname:
        return None
    release = a.get("release_date") or ""
    return AlbumCandidate(
        key=keys.album_key(aname, title),
        title=title,
        artist=aname,
        year=int(release[:4]) if release and release[:4].isdigit() else None,
        cover_url=a.get("cover_big") or a.get("cover_medium") or a.get("cover") or "",
        tracks=tracks or [],
        deezer_id=a.get("id"),
        artist_key=keys.artist_key(aname),
    )


def get_popular_tracks(limit: int = 50) -> List[TrackCandidate]:
    try:
        data = _get("/chart/0/tracks", {"limit": min(limit, 100)})
        out = []
        for t in data.get("data", []):
            c = _to_track(t, source="deezer_chart")
            if c:
                out.append(c)
        return out
    except Exception:
        return []


def get_popular_albums(limit: int = 30) -> List[AlbumCandidate]:
    try:
        data = _get("/chart/0/albums", {"limit": min(limit, 100)})
        return [a for a in (_to_album(x) for x in data.get("data", [])) if a]
    except Exception:
        return []


def get_popular_artists(limit: int = 30) -> List[ArtistCandidate]:
    try:
        data = _get("/chart/0/artists", {"limit": min(limit, 100)})
        return [a for a in (_to_artist(x) for x in data.get("data", [])) if a]
    except Exception:
        return []


def get_related_artists(artist_id, limit: int = 20) -> List[ArtistCandidate]:
    try:
        data = _get(f"/artist/{artist_id}/related", {"limit": min(limit, 100)})
        return [a for a in (_to_artist(x) for x in data.get("data", [])) if a]
    except Exception:
        return []


def get_artist(artist_id):
    try:
        return _get(f"/artist/{artist_id}")
    except Exception:
        return None


def get_artist_top_tracks(artist_id, limit: int = 10) -> List[TrackCandidate]:
    try:
        data = _get(f"/artist/{artist_id}/top", {"limit": min(limit, 100)})
        return [c for c in (_to_track(x, source="deezer_artist_top") for x in data.get("data", [])) if c]
    except Exception:
        return []


def get_album(album_id) -> Optional[dict]:
    try:
        return _get(f"/album/{album_id}")
    except Exception:
        return None


def get_track(track_id) -> Optional[dict]:
    try:
        return _get(f"/track/{track_id}")
    except Exception:
        return None


def get_album_tracks(album_id):
    """Возвращает все треки альбома (с пагинацией для больших альбомов)."""
    out = []
    index = 0
    page = 100
    while True:
        try:
            data = _get(f"/album/{album_id}/tracks", {"limit": page, "index": index})
        except Exception:
            break
        batch = [c for c in (_to_track(x, source="deezer_album") for x in data.get("data", [])) if c]
        if not batch:
            break
        out.extend(batch)
        if len(batch) < page:
            break
        index += page
    return out


def search_tracks(query: str, limit: int = 25) -> List[TrackCandidate]:
    try:
        data = _get("/search/track", {"q": query, "limit": min(limit, 100)})
        return [c for c in (_to_track(x, source="deezer_search") for x in data.get("data", [])) if c]
    except Exception:
        return []


def search_albums(query: str, limit: int = 20) -> List[AlbumCandidate]:
    try:
        data = _get("/search/album", {"q": query, "limit": min(limit, 100)})
        return [a for a in (_to_album(x) for x in data.get("data", [])) if a]
    except Exception:
        return []


def search_artists(query: str, limit: int = 15) -> List[ArtistCandidate]:
    try:
        data = _get("/search/artist", {"q": query, "limit": min(limit, 100)})
        return [a for a in (_to_artist(x) for x in data.get("data", [])) if a]
    except Exception:
        return []


def get_new_releases(limit: int = 30) -> List[AlbumCandidate]:
    """Новые релизы. У Deezer нет общего «новинок» без ключа — берём
    последние альбомы из чарта и популярного поиска по свежим релизам."""
    try:
        data = _get("/search/album", {"q": "new release", "limit": min(limit, 100),
                                      "order": "RANKING"})
        return [a for a in (_to_album(x) for x in data.get("data", [])) if a]
    except Exception:
        return []
