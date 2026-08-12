"""Ограничения и фильтры при генерации (ТЗ 6).

ExclusionSet собирает:
- треки, уже находящиеся в библиотеке (fingerprint artist+title);
- чёрные списки исполнителей и треков;
- историю показов за окна повторов (треки/альбомы/исполнители).
"""
import datetime

import db

from . import cache
from . import config as selections_config
from . import keys


class ExclusionSet:
    def __init__(self):
        self.tracks = set()
        self.artists = set()
        self.albums = set()
        self.library_artists = []

    def allows_track(self, cand):
        if cand.key in self.tracks:
            return False
        if keys.artist_key(cand.artist) in self.artists:
            return False
        return True

    def allows_artist(self, cand):
        return keys.artist_key(cand.name) not in self.artists

    def allows_album(self, cand):
        if cand.key in self.albums:
            return False
        if keys.artist_key(cand.artist) in self.artists:
            return False
        return True


def _build_library_index():
    """Возвращает (track_keys, artist_names, artist_keys) по library_cache."""
    rows = db.query("SELECT title, artist FROM library_cache")
    track_keys = set()
    artist_names = set()
    artist_keys = set()
    for r in rows:
        t = (r["title"] or "").strip()
        a = (r["artist"] or "").strip()
        if t and a:
            track_keys.add(keys.track_key(a, t))
        if a:
            artist_names.add(a)
            artist_keys.add(keys.artist_key(a))
    return track_keys, sorted(artist_names), artist_keys


def build_exclusion():
    """Собирает полный ExclusionSet на текущий день."""
    return _build_exclusion(include_library_artists=True)


def build_track_exclusion():
    """ExclusionSet для секции «Треки дня».

    Исполнители из библиотеки НЕ исключаются (иначе чарт и топ-хиты почти
    полностью выпадают из пула) — остаются только точные дубликаты треков,
    чёрные списки и недавние показы."""
    return _build_exclusion(include_library_artists=False)


def _build_exclusion(include_library_artists):
    cfg = selections_config.load()
    today = datetime.date.today().isoformat()

    ex = ExclusionSet()

    lib_keys, lib_names, lib_artist_keys = _build_library_index()
    ex.tracks |= lib_keys
    if include_library_artists:
        ex.artists |= lib_artist_keys
    ex.library_artists = lib_names

    for r in db.query("SELECT artist_key FROM selection_blacklist_artists"):
        ex.artists.add(r["artist_key"])
    for r in db.query("SELECT track_key FROM selection_blacklist_tracks"):
        ex.tracks.add(r["track_key"])

    track_since = (datetime.date.today() - datetime.timedelta(days=cfg["track_repeat_days"])).isoformat()
    artist_since = (datetime.date.today() - datetime.timedelta(days=cfg["artist_repeat_days"])).isoformat()
    album_since = (datetime.date.today() - datetime.timedelta(days=cfg["album_repeat_days"])).isoformat()

    ex.tracks |= cache.keys_seen("track", track_since)
    ex.artists |= cache.keys_seen("artist", artist_since)
    ex.albums |= cache.keys_seen("album", album_since)

    return ex


def find_similar_library_artist(name):
    """Возвращает имя похожего исполнителя из библиотеки (или None)."""
    from . import keys as K
    best, best_score = None, 0.6
    for a in _build_library_index()[1]:
        score = K.similarity(name, a)
        if score > best_score:
            best, best_score = a, score
    return best
