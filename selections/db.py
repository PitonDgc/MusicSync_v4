"""Запросы к таблицам подборок (обёртки над db.query/execute)."""
import json

import db


# ===== Дни =====

def upsert_day(date, status=None, generated_at=None, error=None):
    db.execute("INSERT OR IGNORE INTO selection_days(date, status) VALUES(?, 'pending')", (date,))
    sets, args = [], []
    if status is not None:
        sets.append("status=?"); args.append(status)
    if generated_at is not None:
        sets.append("generated_at=?"); args.append(generated_at)
    if error is not None:
        sets.append("error=?"); args.append(error)
    if sets:
        args.append(date)
        db.execute(f"UPDATE selection_days SET {', '.join(sets)} WHERE date=?", tuple(args))


def get_day(date):
    return db.query_one("SELECT * FROM selection_days WHERE date=?", (date,))


def list_days(limit=7):
    return db.query(
        "SELECT * FROM selection_days ORDER BY date DESC LIMIT ?", (limit,)
    )


def prune_days(cutoff):
    """Удаляет дни старше cutoff (каскадно — вместе с треками/альбомом/артистом)."""
    db.execute("DELETE FROM selection_days WHERE date<?", (cutoff,))


def ensure_days(start_date, end_date):
    """Создаёт строки дней со статусом pending для диапазона дат."""
    import datetime
    cur = datetime.date.fromisoformat(start_date)
    end = datetime.date.fromisoformat(end_date)
    while cur <= end:
        db.execute("INSERT OR IGNORE INTO selection_days(date, status) VALUES(?, 'pending')", (cur.isoformat(),))
        cur += datetime.timedelta(days=1)


# ===== Треки =====

def clear_tracks(date):
    db.execute("DELETE FROM selection_tracks WHERE date=?", (date,))


def insert_track(date, position, is_discovery, category, cand,
                 local_path="", source_url="", source="", extra=None, duration=None):
    db.execute(
        "INSERT INTO selection_tracks(date, position, is_discovery, category, "
        "track_key, title, artist, album, duration, year, cover_url, "
        "source_url, source, local_path, extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            date, position, 1 if is_discovery else 0, category, cand.key,
            cand.title, cand.artist, cand.album or "",
            duration if duration is not None else (cand.duration or 0),
            cand.year or 0, cand.cover_url or "", source_url, source,
            local_path, json.dumps(extra or {}, ensure_ascii=False),
        ),
    )


def tracks_for(date):
    return db.query("SELECT * FROM selection_tracks WHERE date=? ORDER BY position", (date,))


def get_track(track_id):
    return db.query_one("SELECT * FROM selection_tracks WHERE id=?", (track_id,))


def update_track(track_id, **fields):
    if not fields:
        return
    sets = ", ".join(f"{k}=?" for k in fields)
    args = list(fields.values()) + [track_id]
    db.execute(f"UPDATE selection_tracks SET {sets} WHERE id=?", tuple(args))


def delete_track(track_id):
    db.execute("DELETE FROM selection_tracks WHERE id=?", (track_id,))


# ===== Альбом =====

def set_album(date, album_key, title, artist, year, description, cover_url,
              source_url, tracks_json, category):
    db.execute(
        "INSERT OR REPLACE INTO selection_albums(date, album_key, title, artist, "
        "year, description, cover_url, source_url, tracks_json, category) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (date, album_key, title, artist, year or 0, description or "",
         cover_url or "", source_url or "", json.dumps(tracks_json, ensure_ascii=False),
         category or ""),
    )


def get_album(date):
    return db.query_one("SELECT * FROM selection_albums WHERE date=?", (date,))


def update_album_tracks(date, tracks):
    db.execute(
        "UPDATE selection_albums SET tracks_json=? WHERE date=?",
        (json.dumps(tracks, ensure_ascii=False), date),
    )


# ===== Исполнитель =====

def set_artist(date, artist_key, name, description, country, genres,
               image_url, category, tracks_json):
    db.execute(
        "INSERT OR REPLACE INTO selection_artists(date, artist_key, name, description, "
        "country, genres, image_url, category, tracks_json) VALUES(?,?,?,?,?,?,?,?,?)",
        (date, artist_key, name, description or "", country or "",
         json.dumps(genres or [], ensure_ascii=False), image_url or "",
         category or "", json.dumps(tracks_json, ensure_ascii=False)),
    )


def get_artist(date):
    return db.query_one("SELECT * FROM selection_artists WHERE date=?", (date,))


def update_artist_tracks(date, tracks):
    db.execute(
        "UPDATE selection_artists SET tracks_json=? WHERE date=?",
        (json.dumps(tracks, ensure_ascii=False), date),
    )


# ===== Чёрные списки =====

def blacklist_artists():
    return db.query("SELECT * FROM selection_blacklist_artists ORDER BY name")


def blacklist_tracks():
    return db.query("SELECT * FROM selection_blacklist_tracks ORDER BY artist, title")


def add_blacklist_artist(name):
    db.execute(
        "INSERT OR IGNORE INTO selection_blacklist_artists(artist_key, name) VALUES(?,?)",
        (name_key(name), name),
    )


def add_blacklist_track(title, artist):
    from . import keys
    db.execute(
        "INSERT OR IGNORE INTO selection_blacklist_tracks(track_key, title, artist) VALUES(?,?,?)",
        (keys.track_key(artist, title), title, artist),
    )


def remove_blacklist_artist(key):
    db.execute("DELETE FROM selection_blacklist_artists WHERE artist_key=?", (key,))


def remove_blacklist_track(key):
    db.execute("DELETE FROM selection_blacklist_tracks WHERE track_key=?", (key,))


def delete_day(date):
    db.execute("DELETE FROM selection_days WHERE date=?", (date,))

def name_key(name):
    from . import keys
    return keys.artist_key(name)
