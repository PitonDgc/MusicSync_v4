"""Дисковый кэш обложек альбомов.

Обложки извлекаются из тегов аудиофайлов один раз и сохраняются в
static/covers/<sha1(путь)>.<mtime_ns>.<ext>. Имя содержит версию (mtime),
поэтому старые версии не затираются, а URL на фронте уже снабжается
параметром ?v=mtime_ns — ответ можно отдавать с Cache-Control: immutable.

Для веб-интерфейса дополнительно генерируются производные WebP-обложки
(thumb/medium) один раз и кладутся рядом: <sha1>.<mtime>.<size>.webp.
"""

import hashlib
import io
import os
import threading
import time
from pathlib import Path

from PIL import Image

import services
import tags

COVER_DIR = Path(os.environ.get("MUSIC_COVERS", services.BASE_DIR / "static" / "covers"))

COVER_SIZES = {"thumb": 256, "medium": 512}

_EXT_BY_MIME = {
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/jpeg": ".jpg",
}

_LOCK = threading.Lock()


def _key(file_path: str) -> str:
    return hashlib.sha1(os.path.abspath(file_path).encode("utf-8", "surrogateescape")).hexdigest()[:32]


def _mtime_ns(file_path: str) -> int:
    try:
        return os.stat(file_path).st_mtime_ns
    except OSError:
        return 0


def _store_bytes(name: str, data: bytes):
    """Атомарно сохраняет байты в кэш и возвращает путь к файлу."""
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    final = COVER_DIR / name
    with _LOCK:
        if final.is_file():
            return str(final)
        tmp = COVER_DIR / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            tmp.write_bytes(data)
            os.replace(tmp, final)
        except OSError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
    return str(final)


def _read_original_bytes(file_path: str):
    """Оригинальные байты обложки: из кэша или из тегов файла."""
    cached = cached_cover(file_path)
    if cached:
        try:
            with open(cached, "rb") as f:
                return f.read()
        except OSError:
            pass
    data, _mime = tags.read_cover_art(file_path)
    return data


def cached_derived(file_path: str, size: str):
    """Возвращает путь к закэшированной производной WebP-обложке или None."""
    if size not in COVER_SIZES:
        return None
    mtime = _mtime_ns(file_path)
    if not mtime:
        return None
    try:
        matches = list(COVER_DIR.glob(f"{_key(file_path)}.{mtime}.{size}.webp"))
    except OSError:
        return None
    return str(matches[0]) if matches else None


def ensure_derived(file_path: str, size: str):
    """Возвращает путь к производной WebP-обложке заданного размера.

    Генерируется только один раз и сохраняется на диск; последующие
    запросы получают готовый файл без декодирования/ресайза.
    """
    target = COVER_SIZES.get(size)
    if not target:
        return None
    cached = cached_derived(file_path, size)
    if cached:
        return cached
    data = _read_original_bytes(file_path)
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data))
        img.thumbnail((target, target), Image.LANCZOS)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=82, method=4)
    except Exception:
        return None
    mtime = _mtime_ns(file_path)
    name = f"{_key(file_path)}.{mtime}.{size}.webp"
    return _store_bytes(name, buf.getvalue())


def cached_cover(file_path: str):
    """Возвращает путь к закэшированной обложке для текущей версии файла или None."""
    mtime = _mtime_ns(file_path)
    if not mtime:
        return None
    try:
        matches = list(COVER_DIR.glob(f"{_key(file_path)}.{mtime}.*"))
    except OSError:
        return None
    return str(matches[0]) if matches else None


def store_cover(file_path: str, data: bytes, mime: str):
    """Атомарно сохраняет обложку в дисковый кэш и возвращает путь к файлу."""
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    ext = _EXT_BY_MIME.get(mime, ".jpg")
    name = f"{_key(file_path)}.{_mtime_ns(file_path)}{ext}"
    final = COVER_DIR / name
    with _LOCK:
        if final.is_file():
            return str(final)
        tmp = COVER_DIR / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            tmp.write_bytes(data)
            os.replace(tmp, final)
        except OSError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
    return str(final)


def gc(max_age_days: int = 60, max_bytes: int = 512 * 1024 * 1024):
    """Удаляет устаревшие версии обложек (от прежних mtime) и ограничивает размер."""
    if not COVER_DIR.is_dir():
        return
    cutoff = time.time() - max_age_days * 86400
    files = []
    total = 0
    for p in list(COVER_DIR.iterdir()):
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            try:
                p.unlink()
            except OSError:
                pass
        else:
            files.append((st.st_mtime, st.st_size, p))
            total += st.st_size
    if total > max_bytes:
        files.sort()
        for _, size, p in files:
            try:
                p.unlink()
            except OSError:
                continue
            total -= size
            if total <= max_bytes:
                break


def gc_loop(interval_hours: int = 24):
    """Фоновый цикл чистки кэша: сразу при старте и далее раз в сутки."""
    while True:
        try:
            gc()
        except Exception:
            pass
        time.sleep(interval_hours * 3600)


def prime(file_path: str):
    """Извлекает обложку и кладёт её в диск-кэш (для прогрева при сканировании)."""
    cached = cached_cover(file_path)
    if cached:
        return cached
    data, mime = tags.read_cover_art(file_path)
    if data:
        return store_cover(file_path, data, mime)
    return None
