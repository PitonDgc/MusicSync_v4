"""Резервные источники: iTunes (metainfo) для обложек и кандидатов."""
from typing import List, Optional

import metainfo

from .. import keys
from ..models import AlbumCandidate, ArtistCandidate, TrackCandidate


def _track_from(c, source="itunes") -> Optional[TrackCandidate]:
    title = (c.get("title") or "").strip()
    artist = (c.get("artist") or "").strip()
    if not title or not artist:
        return None
    return TrackCandidate(
        key=keys.track_key(artist, title),
        title=title,
        artist=artist,
        album=c.get("album") or "",
        duration=int(c.get("duration") or 0),
        year=c.get("year") or None,
        cover_url=c.get("artwork_url") or "",
        artist_key=keys.artist_key(artist),
        source=source,
    )


def itunes_track_candidates(query: str, limit: int = 25) -> List[TrackCandidate]:
    try:
        cands = metainfo.itunes_search(query, limit=limit)
    except Exception:
        return []
    out = []
    for c in cands:
        t = _track_from(c)
        if t:
            out.append(t)
    return out


def itunes_album_candidates(query: str = "top albums", limit: int = 15) -> List[AlbumCandidate]:
    """Альбомы iTunes. Треклист подгружается лениво (collection_id)
    в _generate_album — без лишних lookup-запросов, пока альбом не потребуется."""
    try:
        albums = metainfo.itunes_album_search(query, limit=limit)
    except Exception:
        return []
    out = []
    for a in albums:
        title = (a.get("title") or "").strip()
        artist = (a.get("artist") or "").strip()
        if not title or not artist:
            continue
        out.append(AlbumCandidate(
            key=keys.album_key(artist, title),
            title=title,
            artist=artist,
            year=a.get("year") or None,
            cover_url=a.get("artwork_url") or "",
            collection_id=a.get("collectionId") or None,
            artist_key=keys.artist_key(artist),
            source_url="",
        ))
    return out


def itunes_collection_tracks(collection_id) -> List[TrackCandidate]:
    """Треклист iTunes-альбома по collection_id (полные длительности)."""
    try:
        raw = metainfo.itunes_album_tracklist(collection_id)
    except Exception:
        return []
    out = []
    for c in raw:
        t = _track_from(c)
        if t:
            out.append(t)
    return out


def itunes_artist_candidates(query: str = "top artists", limit: int = 15) -> List[ArtistCandidate]:
    """Исполнители iTunes. deezer_id=None — генератор поймёт, что
    топ-треки надо брать из iTunes."""
    try:
        arts = metainfo.itunes_artist_candidates(query, limit=limit)
    except Exception:
        return []
    out = []
    seen = set()
    for a in arts:
        name = (a.get("name") or "").strip()
        if not name:
            continue
        key = keys.artist_key(name)
        if key in seen:
            continue
        seen.add(key)
        out.append(ArtistCandidate(
            key=key,
            name=name,
            image_url=a.get("image_url") or "",
            fans=None,
            deezer_id=None,
        ))
    return out


def itunes_artist_top_tracks(name: str, limit: int = 30) -> List[TrackCandidate]:
    try:
        raw = metainfo.itunes_artist_top_tracks(name, limit=limit)
    except Exception:
        return []
    out = []
    for c in raw:
        t = _track_from(c)
        if t:
            out.append(t)
    return out


def fallback_cover(artist: str, title: str) -> Optional[str]:
    try:
        cands = metainfo.itunes_search(f"{artist} {title}".strip() or "music", limit=3)
        return next((c.get("artwork_url") for c in cands if c.get("artwork_url")), None)
    except Exception:
        return None
