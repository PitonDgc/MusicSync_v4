"""Music Sync Player — точка входа приложения.

Сборка FastAPI-приложения: монтирование статики, запуск фонового скана,
страницы и SSE-канал событий. Все API-роуты вынесены в пакет routers/.
"""

import os
import queue
import threading
import asyncio
import hashlib

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates

import auth
import covercache
import db
import events
import services

from routers import artist, auth as auth_router, library, playlists, themes, tracks, web
from selections import api as selections_api
from selections import generator as selections_generator

app = FastAPI(title="Music Sync Player")

BASE_DIR = services.BASE_DIR
templates = Jinja2Templates(directory=BASE_DIR / "templates")
static_dir = BASE_DIR / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


_asset_versions = {}
_asset_mtimes = {}


def _asset_version(rel):
    """Версия ассета по содержимому файла — браузер заново качает статику
    после каждого изменения (иначе кэшируется старый app.js/styles.css)."""
    path = BASE_DIR / rel
    try:
        st = path.stat()
    except OSError:
        return "0"
    key = (st.st_mtime_ns, st.st_size)
    if _asset_mtimes.get(rel) == key:
        return _asset_versions[rel]
    h = hashlib.md5(path.read_bytes()).hexdigest()[:10]
    _asset_mtimes[rel] = key
    _asset_versions[rel] = h
    return h


def _static_version(name):
    files = {
        "css": "static/css/styles.css",
        "virtualizer": "static/js/virtualizer.js",
        "app": "static/js/app.js",
    }
    return _asset_version(files.get(name, name))


@app.middleware("http")
async def auth_required(request: Request, call_next):
    """Защищает все /api/* (кроме /api/auth/*) cookie-токеном."""
    path = request.url.path
    token = request.cookies.get(auth.COOKIE_NAME)
    payload = auth.decode_token(token) if token else None
    if payload:
        request.state.user = payload
    if path.startswith("/api/") and not path.startswith("/api/auth/"):
        if payload is None:
            return JSONResponse({"detail": "Не авторизован"}, status_code=401)
    return await call_next(request)


app.include_router(library.router)
app.include_router(playlists.router)
app.include_router(tracks.router)
app.include_router(web.router)
app.include_router(artist.router)
app.include_router(selections_api.router)
app.include_router(themes.router)
app.include_router(auth_router.router)


@app.on_event("startup")
def startup():
    db.init_db()
    threading.Thread(target=services._startup_scan, daemon=True).start()
    threading.Thread(target=services._auto_scan_loop, daemon=True).start()
    threading.Thread(target=covercache.gc_loop, daemon=True).start()
    threading.Thread(target=selections_generator.scheduler_loop, daemon=True).start()


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "static_v": {
            "css": _static_version("css"),
            "virtualizer": _static_version("virtualizer"),
            "app": _static_version("app"),
        },
    })


@app.get("/api/events")
async def events_sse(request: Request):
    """SSE-канал событий: библиотека, плейлисты, тексты, загрузки."""
    uid = services.current_user(request)
    async def gen():
        q = events.hub.subscribe(uid)
        try:
            while True:
                try:
                    yield f"data: {q.get_nowait()}\n\n"
                except queue.Empty:
                    await asyncio.sleep(0.4)
                    yield ": ping\n\n"
        finally:
            events.hub.unsubscribe(q)
    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


PORT = int(os.environ.get("PORT", 8000))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=PORT,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
