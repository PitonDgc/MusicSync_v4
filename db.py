import os
import sqlite3
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("MUSIC_DB", BASE_DIR / "music.db"))

_lock = threading.Lock()

TRASH_NAME = "Корзина"

SCHEMA = """
CREATE TABLE IF NOT EXISTS library_cache (
    user_id    INTEGER NOT NULL,
    path       TEXT NOT NULL,
    filename   TEXT NOT NULL,
    folder     TEXT DEFAULT '',
    title      TEXT DEFAULT '',
    artist     TEXT DEFAULT '',
    album      TEXT DEFAULT '',
    genre      TEXT DEFAULT '',
    year       INTEGER DEFAULT 0,
    track_no   INTEGER DEFAULT 0,
    duration   INTEGER DEFAULT 0,
    size_kb    REAL DEFAULT 0,
    size       INTEGER DEFAULT 0,
    mtime_ns   INTEGER DEFAULT 0,
    has_cover  INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, path)
);

CREATE TABLE IF NOT EXISTS playlists (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    name       TEXT NOT NULL,
    folder     TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    path        TEXT NOT NULL,
    position    INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, path)
);

CREATE TABLE IF NOT EXISTS favorites (
    user_id    INTEGER NOT NULL,
    path       TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, path)
);

CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    path       TEXT NOT NULL,
    played_at  TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS play_counts (
    user_id INTEGER NOT NULL,
    path    TEXT NOT NULL,
    count   INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, path)
);

CREATE TABLE IF NOT EXISTS lyrics (
    user_id    INTEGER NOT NULL,
    path       TEXT NOT NULL,
    synced     INTEGER DEFAULT 0,
    content    TEXT DEFAULT '',
    updated_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, path)
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user',
    music_root    TEXT NOT NULL DEFAULT '',
    created_at    TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS artist_meta (
    name   TEXT PRIMARY KEY,
    avatar TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS selection_days (
    date            TEXT PRIMARY KEY,
    status          TEXT NOT NULL DEFAULT 'pending',
    generated_at    TEXT,
    error           TEXT
);

CREATE TABLE IF NOT EXISTS selection_tracks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT NOT NULL,
    position        INTEGER NOT NULL,
    is_discovery    INTEGER NOT NULL DEFAULT 0,
    category        TEXT,
    track_key       TEXT NOT NULL,
    title           TEXT,
    artist          TEXT,
    album           TEXT,
    duration        INTEGER,
    year            INTEGER,
    cover_url       TEXT,
    source_url      TEXT,
    source          TEXT,
    local_path      TEXT DEFAULT '',
    downloaded      INTEGER NOT NULL DEFAULT 0,
    extra           TEXT,
    FOREIGN KEY (date) REFERENCES selection_days(date) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS selection_albums (
    date            TEXT PRIMARY KEY,
    album_key       TEXT NOT NULL,
    title           TEXT,
    artist          TEXT,
    year            INTEGER,
    description     TEXT,
    cover_url       TEXT,
    source_url      TEXT,
    tracks_json     TEXT,
    category        TEXT,
    FOREIGN KEY (date) REFERENCES selection_days(date) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS selection_artists (
    date            TEXT PRIMARY KEY,
    artist_key      TEXT NOT NULL,
    name            TEXT,
    description     TEXT,
    country         TEXT,
    genres          TEXT,
    image_url       TEXT,
    category        TEXT,
    tracks_json     TEXT,
    FOREIGN KEY (date) REFERENCES selection_days(date) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS selection_blacklist_artists (
    artist_key      TEXT PRIMARY KEY,
    name            TEXT,
    added_at        TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS selection_blacklist_tracks (
    track_key       TEXT PRIMARY KEY,
    title           TEXT,
    artist          TEXT,
    added_at        TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS selection_history (
    object_type     TEXT NOT NULL,
    object_key      TEXT NOT NULL,
    date            TEXT NOT NULL,
    PRIMARY KEY (object_type, object_key, date)
);
"""


def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _create_indexes(conn):
    """Индексы создаются после миграции, т.к. user_id-колонки появляются в ней."""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_library_artist ON library_cache(user_id, artist)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_library_album  ON library_cache(user_id, album)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_library_folder ON library_cache(user_id, folder)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_library_genre  ON library_cache(user_id, genre)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_playlists_folder ON playlists(folder)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_playlist_tracks ON playlist_tracks(playlist_id, position)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_selection_history_type_key ON selection_history(object_type, object_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_selection_tracks_date ON selection_tracks(date, position)")


def init_db():
    conn = get_conn()
    try:
        # Foreign keys выключены на время миграции: пересоздание таблиц через
        # DROP TABLE иначе каскадно стирает зависимые строки (playlist_tracks).
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.executescript(SCHEMA)
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(library_cache)").fetchall()]
        if "added_at" not in cols:
            conn.execute("ALTER TABLE library_cache ADD COLUMN added_at INTEGER DEFAULT 0")
            conn.execute("UPDATE library_cache SET added_at = CAST(mtime_ns / 1000000000 AS INTEGER)")
        for col in ("bitrate", "sample_rate", "bits_per_sample"):
            if col not in cols:
                conn.execute(f"ALTER TABLE library_cache ADD COLUMN {col} INTEGER DEFAULT 0")
        pcols = [r["name"] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()]
        if "folder" not in pcols:
            conn.execute("ALTER TABLE playlists ADD COLUMN folder TEXT")
        ucols = [r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        if "role" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
        if "music_root" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN music_root TEXT NOT NULL DEFAULT ''")
        if "active_theme" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN active_theme TEXT NOT NULL DEFAULT 'dark'")
        _migrate_user_scoping(conn)
        _create_indexes(conn)
        conn.commit()
    finally:
        conn.close()
    reconcile_folder_playlists(_admin_uid())


def _admin_uid():
    """UID первого (админского) пользователя; None, если пользователей ещё нет."""
    row = query_one("SELECT id FROM users ORDER BY id LIMIT 1")
    return row["id"] if row else None


def _rebuild(conn, table, create_sql, copy_cols, backfill_uid):
    """Пересоздаёт таблицу с новым ключом, копируя данные и проставляя user_id."""
    old = table
    new = f"_new_{table}"
    conn.execute(f"DROP TABLE IF EXISTS {new}")
    conn.execute(create_sql)
    cols = ", ".join(copy_cols)
    if backfill_uid is not None:
        conn.execute(
            f"INSERT INTO {new} (user_id, {cols}) "
            f"SELECT ?, {cols} FROM {old}",
            (backfill_uid,),
        )
    else:
        conn.execute(
            f"INSERT INTO {new} (user_id, {cols}) "
            f"SELECT 0, {cols} FROM {old}",
        )
    conn.execute(f"DROP TABLE {old}")
    conn.execute(f"ALTER TABLE {new} RENAME TO {old}")


def _migrate_user_scoping(conn):
    """Переводит глобальные таблицы на user_id (один раз на старой БД)."""
    admin = _admin_uid()
    for table in ("library_cache", "playlists", "favorites", "play_counts", "lyrics"):
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if "user_id" in cols:
            continue
        if table == "library_cache":
            cols = ["path", "filename", "folder", "title", "artist", "album", "genre",
                    "year", "track_no", "duration", "size_kb", "size", "mtime_ns",
                    "has_cover", "added_at", "bitrate", "sample_rate", "bits_per_sample"]
            create_sql = (
                "CREATE TABLE _new_library_cache ("
                " user_id INTEGER NOT NULL, path TEXT NOT NULL, filename TEXT NOT NULL,"
                " folder TEXT DEFAULT '', title TEXT DEFAULT '', artist TEXT DEFAULT '',"
                " album TEXT DEFAULT '', genre TEXT DEFAULT '', year INTEGER DEFAULT 0,"
                " track_no INTEGER DEFAULT 0, duration INTEGER DEFAULT 0,"
                " size_kb REAL DEFAULT 0, size INTEGER DEFAULT 0, mtime_ns INTEGER DEFAULT 0,"
                " has_cover INTEGER DEFAULT 0, added_at INTEGER DEFAULT 0,"
                " bitrate INTEGER DEFAULT 0, sample_rate INTEGER DEFAULT 0,"
                " bits_per_sample INTEGER DEFAULT 0, PRIMARY KEY (user_id, path))"
            )
        elif table == "playlists":
            cols = ["id", "name", "folder", "created_at"]
            create_sql = (
                "CREATE TABLE _new_playlists ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
                " name TEXT NOT NULL, folder TEXT, created_at TEXT DEFAULT (datetime('now')),"
                " UNIQUE (user_id, name))"
            )
        elif table == "favorites":
            cols = ["path", "created_at"]
            create_sql = (
                "CREATE TABLE _new_favorites ("
                " user_id INTEGER NOT NULL, path TEXT NOT NULL,"
                " created_at TEXT DEFAULT (datetime('now')), PRIMARY KEY (user_id, path))"
            )
        elif table == "play_counts":
            cols = ["path", "count"]
            create_sql = (
                "CREATE TABLE _new_play_counts ("
                " user_id INTEGER NOT NULL, path TEXT NOT NULL,"
                " count INTEGER DEFAULT 0, PRIMARY KEY (user_id, path))"
            )
        else:  # lyrics
            cols = ["path", "synced", "content", "updated_at"]
            create_sql = (
                "CREATE TABLE _new_lyrics ("
                " user_id INTEGER NOT NULL, path TEXT NOT NULL,"
                " synced INTEGER DEFAULT 0, content TEXT DEFAULT '',"
                " updated_at TEXT DEFAULT (datetime('now')), PRIMARY KEY (user_id, path))"
            )
        _rebuild(conn, table, create_sql, cols, admin)

    hcols = [r["name"] for r in conn.execute("PRAGMA table_info(history)").fetchall()]
    if "user_id" not in hcols:
        conn.execute("ALTER TABLE history ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
        if admin is not None:
            conn.execute("UPDATE history SET user_id=?", (admin,))

    if admin is not None:
        for table in ("library_cache", "playlists", "favorites", "play_counts", "lyrics"):
            conn.execute(f"UPDATE {table} SET user_id=? WHERE user_id=0", (admin,))


def reconcile_folder_playlists(user_id):
    """Создаёт плейлисты-папки для папок первого уровня библиотеки пользователя,
    у которых их ещё нет. Пустые плейлисты-папки, чьей папки больше нет
    в кеше пользователя, удаляются."""
    rows = query(
        "SELECT DISTINCT folder FROM library_cache WHERE user_id=? "
        "AND folder!='' AND folder!=? ORDER BY folder",
        (user_id, TRASH_NAME),
    )
    mapped = {r["folder"] for r in query(
        "SELECT folder FROM playlists WHERE user_id=? AND folder IS NOT NULL AND folder!=''",
        (user_id,),
    )}
    for r in rows:
        f = r["folder"]
        if f in mapped:
            continue
        name = f.split("/")[-1] or f
        base, n = name, 2
        while query_one("SELECT 1 FROM playlists WHERE user_id=? AND name=?", (user_id, name)):
            name = f"{base} ({n})"
            n += 1
        execute("INSERT INTO playlists(user_id, name, folder) VALUES(?,?,?)", (user_id, name, f))
        mapped.add(f)

    present = {r["folder"] for r in rows}
    if present:
        orphan_sql = (
            "SELECT id FROM playlists WHERE user_id=? AND folder IS NOT NULL "
            "AND folder!='' AND folder NOT IN ("
            + ",".join("?" for _ in present) + ")"
        )
        orphan_args = (user_id,) + tuple(present)
    else:
        orphan_sql = (
            "SELECT id FROM playlists WHERE user_id=? AND folder IS NOT NULL AND folder!=''"
        )
        orphan_args = (user_id,)
    for r in query(orphan_sql, orphan_args):
        cnt = query_one("SELECT COUNT(*) c FROM playlist_tracks WHERE playlist_id=?",
                        (r["id"],))["c"]
        if cnt == 0:
            execute("DELETE FROM playlists WHERE id=?", (r["id"],))


def query(sql, args=()):
    with _lock:
        conn = get_conn()
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()


def query_one(sql, args=()):
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql, args=()):
    with _lock:
        conn = get_conn()
        try:
            conn.execute(sql, args)
            conn.commit()
        finally:
            conn.close()


def executemany(sql, seq):
    with _lock:
        conn = get_conn()
        try:
            conn.executemany(sql, seq)
            conn.commit()
        finally:
            conn.close()


def get_setting(key, default=None):
    row = query_one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default


def set_setting(key, value):
    execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
