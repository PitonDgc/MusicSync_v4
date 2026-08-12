"""Поиск и скачивание треков из интернета."""

import json
import time
import threading
import uuid

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse

import db
import schemas
import services
import webdl

router = APIRouter(prefix="/api", tags=["web"])

# Состояние фоновых загрузок из интернета: id -> {"state": ..., "cancel": {"stop": bool}}
DL_PROGRESS = {}
DL_LOCK = threading.Lock()


@router.get("/web/search")
def web_search(q: str = Query(...), limit: int = Query(6, ge=1, le=50)):
    """Ищет треки в интернете (цепочка источников: SoundCloud → YouTube)."""
    try:
        return webdl.search(q, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Поиск не удался: {exc}")


@router.get("/web/search/stream")
def web_search_stream(q: str = Query(...), limit: int = Query(6, ge=1, le=50)):
    """Потоковый поиск (SSE): каждый источник отдаётся по мере готовности.

    Первые результаты (Яндекс, Bandcamp, archive.org) приходят за 1-5 секунд,
    YouTube Music — позже. События: "results" (data: {"source", "results"}),
    затем "done". Клиент закрывает поток по событию done."""
    def gen():
        try:
            for name, results in webdl.iter_search(q, limit=limit):
                payload = json.dumps(
                    {"source": name, "results": results}, ensure_ascii=False
                )
                yield f"event: results\ndata: {payload}\n\n"
        except Exception as exc:
            payload = json.dumps({"error": str(exc)}, ensure_ascii=False)
            yield f"event: error\ndata: {payload}\n\n"
        finally:
            yield "event: done\ndata: {}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/web/preview")
def web_preview(url: str = Query(...)):
    """Перенаправляет на прямую аудиоссылку для прослушивания."""
    try:
        direct = webdl.get_direct(url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Не удалось получить аудио: {exc}")
    return RedirectResponse(direct, headers={
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
    })


def _collect_matches(enriched, eff_a, eff_t, duration, cap=3):
    """Ищет совпадения по гибким правилам для одной пары (исполнитель, название)."""
    n_a, n_t = services._norm(eff_a), services._norm(eff_t)
    if not n_t:
        return []
    matches = []
    for e in enriched:
        r = e["row"]
        if not services._title_ok(e["n_t"], n_t):
            continue
        if not services._artist_ok(e["n_a"], n_a):
            continue
        if duration and r["duration"] and abs(r["duration"] - duration) > 3:
            continue
        matches.append({
            "path": r["path"],
            "title": r["title"],
            "artist": r["artist"],
            "duration": r["duration"],
            "folder": r["folder"],
        })
        if len(matches) >= cap:
            break
    return matches


@router.post("/web/check")
def web_check(payload: schemas.WebCheckRequest, request: Request = None):
    """Ищет в библиотеке совпадения по названию+исполнителю (±3 с длительности).

    Сравнение гибкое: названия типа «Skillet - Hero» (исполнитель и название
    в одной строке) и «Skillet Official» vs «Skillet» тоже считаются совпадением.
    Если прямое прочтение «Исполнитель - Название» ничего не дало и исполнитель
    не указан, пробуем обратное «Название - Исполнитель».
    """
    uid = services.current_user(request)
    rows = db.query(
        "SELECT path, title, artist, duration, folder FROM library_cache WHERE user_id=?",
        (uid,),
    )
    enriched = []
    for r in rows:
        eff_a, eff_t = webdl.split_artist_title(r["title"], r["artist"])
        enriched.append({
            "row": r,
            "n_a": services._norm(eff_a),
            "n_t": services._norm(eff_t),
        })
    out = []
    for it in payload.tracks or []:
        e_a, e_t = webdl.split_artist_title(it.title or "", it.artist or "")
        matches = _collect_matches(enriched, e_a, e_t, it.duration)
        if not matches and not (it.artist or "").strip():
            parts = webdl.split_title_parts(it.title or "")
            if len(parts) == 2:
                matches = _collect_matches(enriched, parts[1], parts[0], it.duration)
        if it.duration:
            matches.sort(key=lambda x: abs((x["duration"] or 0) - it.duration))
        out.append({"matches": matches})
    return {"results": out}


@router.post("/web/download")
def web_download(payload: schemas.WebDownloadRequest, request: Request):
    """Запускает скачивание в фоновом потоке и сразу возвращает download_id."""
    uid = services.current_user(request)
    download_id = uuid.uuid4().hex
    state = {
        "status": "starting", "percent": 0, "detail": "Подготовка…",
        "filename": None, "path": None,
    }
    cancel = {"stop": False}
    with DL_LOCK:
        DL_PROGRESS[download_id] = {"state": state, "cancel": cancel, "uid": uid}

    def on_progress(stage, value):
        if stage == "download":
            state["status"] = "downloading"
            state["percent"] = round(value or 0)
            state["detail"] = f"Скачивание… {state['percent']}%"
        elif stage == "postprocess":
            state["status"] = "postprocess"
            state["percent"] = 100
            state["detail"] = "Конвертация…"
        elif stage == "done":
            state["percent"] = 100

    def _finish(status, detail):
        state["status"] = status
        state["detail"] = detail
        state["finished_at"] = time.time()

    def run():
        try:
            result = webdl.download(
                payload.url, services.user_root(uid),
                artist=payload.artist, title=payload.title, thumbnail=payload.thumbnail,
                progress=on_progress, cancel=cancel,
            )
        except Exception as exc:
            if cancel["stop"]:
                _finish("cancelled", "Отменено")
            else:
                _finish("error", str(exc))
            return
        state["filename"] = result["filename"]
        state["path"] = result["path"]
        _finish("done", "Скачано")
        services._run_scan("web-download", uid)

    threading.Thread(target=run, daemon=True).start()
    return {"status": "started", "download_id": download_id}


@router.get("/web/download/progress/{download_id}")
def web_download_progress(download_id: str):
    """Возвращает текущий статус и процент фоновой загрузки."""
    with DL_LOCK:
        entry = DL_PROGRESS.get(download_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Загрузка не найдена")
    state = entry["state"]
    if state.get("finished_at") and time.time() - state["finished_at"] > 120:
        with DL_LOCK:
            DL_PROGRESS.pop(download_id, None)
        return {"status": "done", "detail": "Скачано"}
    return state


@router.post("/web/download/cancel/{download_id}")
def web_download_cancel(download_id: str, request: Request):
    """Просит фоновый поток остановить загрузку (только свою)."""
    uid = services.current_user(request)
    with DL_LOCK:
        entry = DL_PROGRESS.get(download_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Загрузка не найдена")
    if entry.get("uid") != uid:
        raise HTTPException(status_code=403, detail="Чужая загрузка")
    entry["cancel"]["stop"] = True
    return {"status": "ok"}
