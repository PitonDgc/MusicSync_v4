"""Кэш истории показов (антиповторы) — ТЗ 6 и 10.2 (selection_history)."""
import db


def record(date, object_type, object_key):
    if not object_key:
        return
    db.execute(
        "INSERT OR IGNORE INTO selection_history(object_type, object_key, date) VALUES(?,?,?)",
        (object_type, object_key, date),
    )


def keys_seen(object_type, since_date):
    rows = db.query(
        "SELECT object_key FROM selection_history "
        "WHERE object_type=? AND date>=?",
        (object_type, since_date),
    )
    return {r["object_key"] for r in rows}


def record_day(date, track_keys, artist_keys, album_keys):
    for k in track_keys:
        record(date, "track", k)
    for k in artist_keys:
        record(date, "artist", k)
    for k in album_keys:
        record(date, "album", k)
