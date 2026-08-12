"""Плейлисты: CRUD и треки в плейлистах."""

import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

import db
import events
import schemas
import services

router = APIRouter(prefix="/api", tags=["playlists"])


@router.get("/playlists")
def list_playlists(request: Request):
    uid = services.current_user(request)
    rows = db.query(
        "SELECT id, name, folder, created_at FROM playlists "
        "WHERE user_id=? ORDER BY name COLLATE NOCASE",
        (uid,),
    )
    out = []
    for r in rows:
        d = services.playlist_row_to_dict(r)
        d["track_count"] = len(services.playlist_member_paths(r["id"], r["folder"], uid))
        out.append(d)
    return {"playlists": out}


@router.post("/playlists")
def create_playlist(payload: schemas.PlaylistCreate, request: Request):
    uid = services.current_user(request)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Название не указано")
    if db.query_one("SELECT 1 FROM playlists WHERE user_id=? AND name=?", (uid, name)):
        raise HTTPException(status_code=409, detail="Плейлист с таким названием уже есть")
    db.execute("INSERT INTO playlists(user_id, name) VALUES(?,?)", (uid, name))
    p = db.query_one(
        "SELECT id, name, folder, created_at FROM playlists WHERE user_id=? AND name=?",
        (uid, name),
    )
    d = services.playlist_row_to_dict(p)
    d["track_count"] = 0
    events.hub.emit("playlist_updated", playlist_id=p["id"], user_id=uid)
    return d


@router.delete("/playlists/{pid}")
def delete_playlist(pid: int, request: Request,
                    payload: Optional[schemas.PlaylistDeleteRequest] = None):
    uid = services.current_user(request)
    p = services.get_playlist_or_404(pid, uid)
    folder = p["folder"] or None
    mode = (payload.mode if payload else "playlist").strip()
    if folder:
        if mode not in ("only", "with_tracks"):
            raise HTTPException(
                status_code=400,
                detail="Для папки-плейлиста укажите mode: only (файлы в корень) или with_tracks (в Корзину)",
            )
        rows = db.query(
            "SELECT path FROM library_cache WHERE user_id=? AND folder=?",
            (uid, folder),
        )
        count, errors = 0, 0
        for r in rows:
            try:
                if mode == "only":
                    services.move_file(r["path"], "", uid)
                else:
                    services.trash_file(r["path"], uid)
                count += 1
            except Exception as exc:
                errors += 1
                print(f"[playlist] delete {mode} {r['path']}: {exc}")
        db.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (pid,))
        db.execute("DELETE FROM playlists WHERE id=?", (pid,))
        db.reconcile_folder_playlists(uid)
        full_dir = os.path.join(services.user_root(uid), folder.replace("/", os.sep))
        dir_gone = False
        if os.path.isdir(full_dir):
            try:
                os.rmdir(full_dir)
                dir_gone = True
            except OSError:
                dir_gone = False
        events.hub.emit("playlist_updated", playlist_id=pid, user_id=uid)
        return {
            "status": "ok", "mode": mode, "count": count,
            "errors": errors, "folder_deleted": dir_gone,
        }
    db.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (pid,))
    db.execute("DELETE FROM playlists WHERE id=?", (pid,))
    events.hub.emit("playlist_updated", playlist_id=pid, user_id=uid)
    return {"status": "ok"}


@router.get("/playlists/{pid}")
def get_playlist(
    pid: int,
    request: Request,
    limit: int = 250,
    offset: int = 0,
    sort: str = "title",
):
    uid = services.current_user(request)
    p = services.get_playlist_or_404(pid, uid)
    folder = p["folder"] or None
    native = []
    if folder:
        native = db.query(
            "SELECT * FROM library_cache WHERE user_id=? AND folder=? "
            "ORDER BY folder, title",
            (uid, folder),
        )
    links = db.query(
        """
        SELECT t.* FROM playlist_tracks pt
        JOIN library_cache t ON t.path = pt.path
        WHERE pt.playlist_id=?
        ORDER BY pt.position, pt.rowid
        """,
        (pid,),
    )
    seen = {r["path"] for r in native}
    tracks = [services.row_to_track(r) for r in native]
    for r in links:
        if r["path"] in seen:
            continue
        seen.add(r["path"])
        tracks.append(services.row_to_track(r))

    if sort == "new":
        tracks.sort(key=lambda t: (t.get("mtime_ns") or 0, t.get("title") or ""), reverse=True)
    else:
        tracks.sort(key=lambda t: (t.get("title") or "").casefold())

    total = len(tracks)
    sliced = tracks[offset:offset + limit]

    d = services.playlist_row_to_dict(p)
    d["tracks"] = sliced
    d["total"] = total
    d["limit"] = limit
    d["offset"] = offset
    d["has_more"] = offset + len(sliced) < total
    return d


@router.post("/playlists/{pid}/tracks")
def add_playlist_track(pid: int, payload: schemas.PlaylistTrackAdd, request: Request):
    uid = services.current_user(request)
    services.get_playlist_or_404(pid, uid)
    if not db.query_one(
        "SELECT 1 FROM library_cache WHERE user_id=? AND path=?", (uid, payload.path)
    ):
        raise HTTPException(status_code=404, detail="Трек не найден в библиотеке")
    if not db.query_one("SELECT 1 FROM playlist_tracks WHERE playlist_id=? AND path=?",
                        (pid, payload.path)):
        m = db.query_one(
            "SELECT COALESCE(MAX(position), -1) AS m FROM playlist_tracks WHERE playlist_id=?",
            (pid,),
        )
        db.execute(
            "INSERT INTO playlist_tracks(playlist_id, path, position) VALUES(?,?,?)",
            (pid, payload.path, m["m"] + 1),
        )
    events.hub.emit("playlist_updated", playlist_id=pid, path=payload.path, user_id=uid)
    return {"status": "ok"}


@router.delete("/playlists/{pid}/tracks/{file_path:path}")
def remove_playlist_track(pid: int, file_path: str, request: Request):
    uid = services.current_user(request)
    p = services.get_playlist_or_404(pid, uid)
    native = bool(
        p["folder"]
        and db.query_one(
            "SELECT 1 FROM library_cache WHERE user_id=? AND path=? AND folder=?",
            (uid, file_path, p["folder"]),
        )
    )
    db.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND path=?", (pid, file_path))
    if native:
        services.move_file(file_path, "", uid)
        db.reconcile_folder_playlists(uid)
    events.hub.emit("playlist_updated", playlist_id=pid, path=file_path, user_id=uid)
    return {"status": "ok"}
