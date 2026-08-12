import os
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import db
import tags

SUPPORTED_FORMATS = {".mp3", ".flac", ".m4a", ".ogg", ".wma", ".wav"}

TRASH_NAME = db.TRASH_NAME

_COLUMNS = (
    "path", "filename", "folder", "title", "artist", "album", "genre",
    "year", "track_no", "duration", "size_kb", "size", "mtime_ns", "has_cover",
    "added_at", "bitrate", "sample_rate", "bits_per_sample",
)

_UPSERT_SQL = """
INSERT INTO library_cache
(user_id, path, filename, folder, title, artist, album, genre, year, track_no,
 duration, size_kb, size, mtime_ns, has_cover, added_at,
 bitrate, sample_rate, bits_per_sample)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,strftime('%s','now'),
 ?,?,?)
ON CONFLICT(user_id, path) DO UPDATE SET
    filename=excluded.filename, folder=excluded.folder, title=excluded.title,
    artist=excluded.artist, album=excluded.album, genre=excluded.genre,
    year=excluded.year, track_no=excluded.track_no, duration=excluded.duration,
    size_kb=excluded.size_kb, size=excluded.size, mtime_ns=excluded.mtime_ns,
    has_cover=excluded.has_cover,
    bitrate=excluded.bitrate, sample_rate=excluded.sample_rate,
    bits_per_sample=excluded.bits_per_sample
"""


_EXCLUDED_DIRS = {db.TRASH_NAME.lower(), "selections", "selections_cache"}


def _iter_audio(root):
    """Обходит аудиофайлы, исключая Корзину и папку подборок (staging)."""
    exclusions = set(_EXCLUDED_DIRS)
    try:
        from selections import config as sel_config
        exclusions.add(os.path.basename(sel_config.staging_dir()).lower())
    except Exception:
        pass
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in exclusions]
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in SUPPORTED_FORMATS:
                yield dirpath, fn


def _read_entry(root, rel):
    full = os.path.join(root, rel)
    try:
        st_before = os.stat(full)
        meta = tags.read_tags(full)
        cover, _ = tags.read_cover_art(full)
        st = os.stat(full)
    except OSError:
        return None
    # Файл меняется прямо во время чтения (например, пользователь пишет теги
    # метаданных): не записываем устаревшие данные в БД — следующий скан
    # подхватит актуальное состояние.
    if (st.st_size, st.st_mtime_ns) != (st_before.st_size, st_before.st_mtime_ns):
        return None
    parts = Path(rel).parts
    return (
        rel,
        os.path.basename(rel),
        parts[0] if len(parts) > 1 else "",
        meta["title"], meta["artist"], meta["album"], meta["genre"],
        meta["year"], meta["track_no"], meta["duration"],
        round(st.st_size / 1024, 1), st.st_size, st.st_mtime_ns,
        1 if cover else 0,
        meta["bitrate"], meta["sample_rate"], meta["bits_per_sample"],
    )


SCAN_VERSION = "3"


def scan(root, user_id):
    """Инкрементальный скан библиотеки пользователя: читает теги только у
    изменённых файлов."""
    root = os.path.abspath(root)
    version_key = f"scan_version:{user_id}"
    force = db.get_setting(version_key) != SCAN_VERSION
    if force:
        db.execute("DELETE FROM library_cache WHERE user_id=?", (user_id,))
    cached = {
        r["path"]: r
        for r in db.query(
            "SELECT path, size, mtime_ns FROM library_cache WHERE user_id=?", (user_id,)
        )
    }
    seen = set()
    changed = []
    missing = []

    for dirpath, fn in _iter_audio(root):
        full = os.path.join(dirpath, fn)
        rel = os.path.relpath(full, root).replace(os.sep, "/")
        seen.add(rel)
        try:
            st = os.stat(full)
        except OSError:
            missing.append(rel)
            continue
        prev = cached.get(rel)
        if prev and prev["size"] == st.st_size and prev["mtime_ns"] == st.st_mtime_ns:
            continue
        changed.append(rel)

    stale = [p for p in cached if p not in seen and p not in missing]

    rows = []
    if changed:
        with ThreadPoolExecutor(max_workers=16) as pool:
            for r in pool.map(lambda rel: _read_entry(root, rel), changed):
                if r:
                    rows.append(r)

    read_set = {r[0] for r in rows}
    added_paths = [p for p in changed if p not in cached and p in read_set]
    updated_paths = [p for p in changed if p in cached and p in read_set]
    removed_paths = stale + missing

    if rows:
        db.executemany(_UPSERT_SQL, [(user_id, *r) for r in rows])
    if removed_paths:
        q = ",".join("?" for _ in removed_paths)
        db.executemany(
            "DELETE FROM library_cache WHERE user_id=? AND path=?",
            [(user_id, p) for p in removed_paths],
        )
        db.executemany(
            "DELETE FROM playlist_tracks WHERE path=? AND playlist_id IN "
            "(SELECT id FROM playlists WHERE user_id=?)",
            [(p, user_id) for p in removed_paths],
        )
        for t in ("lyrics", "favorites", "history", "play_counts"):
            db.executemany(
                f"DELETE FROM {t} WHERE user_id=? AND path=?",
                [(user_id, p) for p in removed_paths],
            )

    db.set_setting(f"last_scan:{user_id}", str(int(time.time())))
    db.set_setting(version_key, SCAN_VERSION)
    db.reconcile_folder_playlists(user_id)
    return {
        "added": len(rows),
        "removed": len(removed_paths),
        "total": len(seen),
        "added_paths": added_paths,
        "updated_paths": updated_paths,
        "removed_paths": removed_paths,
    }
