"""Разрешение играбельных URL и предзагрузка треков через webdl (yt-dlp)."""
import os

import tags
import webdl

from .. import config as selections_config
from . import archiveorg, bandcamp


def _tolerance():
    return selections_config.load()["duration_tolerance"]


def _min_seconds():
    return selections_config.load()["min_track_seconds"]


def _expected_range(expected_duration):
    """Возвращает (минимальная, максимальная) длительность в секундах.

    Если ожидаемая длительность неизвестна (0) — (0, бесконечность)."""
    if not expected_duration:
        return 0.0, float("inf")
    tol = _tolerance()
    return (
        max(0.0, expected_duration * (1 - tol)),
        expected_duration * (1 + tol),
    )


def _candidate_ok(r, expected_duration):
    """Проверяет длительность кандидата против ожидаемой.

    Короткие результаты (30-секундные превью/обрывки) отбрасываются всегда,
    даже когда ожидаемая длительность неизвестна."""
    dur = r.get("duration") or 0
    if not dur:
        return True
    if dur < _min_seconds():
        return False
    lo, hi = _expected_range(expected_duration)
    return lo <= dur <= hi


def resolve_url(artist, title, expected_duration=None, timeout=45, album=""):
    """Ищет играбельный URL трека. Возвращает url или None.

    Сначала основной поиск через webdl (YouTube Music/SoundCloud/YouTube);
    если ничего валидного не нашлось — фолбэки: Bandcamp, затем Archive.org.
    Кандидаты, чья длительность не укладывается в ожидаемую с допуском
    `duration_tolerance`, отбрасываются (обычно это live-версии и каверы).
    album — необязательный контекст для приоритизации официальных версий.
    """
    q = f"{artist} {title}".strip()
    if not q:
        return None
    try:
        res = webdl.search(q, limit=4, album=album)
    except Exception:
        res = None
    for r in (res or {}).get("results") or []:
        if _candidate_ok(r, expected_duration):
            return r.get("url")

    # Фолбэк 1: Bandcamp (поиск через DDG, страницы доступны без защиты).
    try:
        for url in bandcamp.search_track(artist, title, limit=3):
            if _candidate_ok({"duration": 0}, expected_duration):
                return url
    except Exception:
        pass

    # Фолбэк 2: Archive.org (прямые аудиофайлы, длительность известна).
    try:
        for cand in archiveorg.search_track(artist, title, limit=5):
            if _candidate_ok(cand, expected_duration):
                return cand["url"]
    except Exception:
        pass
    return None


def _read_duration(path):
    try:
        return tags.read_tags(path).get("duration") or 0
    except Exception:
        return 0


def download_to_staging(url, artist, title, thumbnail="",
                        expected_duration=None, progress=None, cancel=None,
                        timeout=300, target_dir=None):
    """Скачивает полный трек в папку подборок (или target_dir). Возвращает
    абсолютный путь к файлу или None при ошибке.

    Если target_dir задан — файлы складываются туда (например, в папку дня
    «ДД_ММ»), иначе — в корневую папку подборок.
    После скачивания длительность проверяется по тегам: файл короче
    `min_track_seconds` или заметно короче ожидаемого (live/обрыв) удаляется,
    возвращается None.
    """
    root = target_dir or selections_config.staging_dir()
    try:
        result = webdl.download(
            url, root,
            artist=artist, title=title, thumbnail=thumbnail,
            progress=progress, cancel=cancel, timeout=timeout,
        )
    except Exception:
        return None
    if not result or not result.get("path"):
        return None
    full = os.path.join(root, result["path"])
    if not os.path.isfile(full):
        return None
    cfg = selections_config.load()
    min_sec = cfg["min_track_seconds"]
    dur = _read_duration(full)
    if not dur:
        # Теги не читаются — оцениваем длительность по размеру при
        # максимальном битрейте (320kbps ≈ 40 КБ/с). Это верхняя граница:
        # если её не хватает до минимума — файл точно слишком короткий.
        size = os.path.getsize(full)
        max_dur = size / 40000.0
        lo, _hi = _expected_range(expected_duration)
        if max_dur < min_sec or max_dur < lo:
            try:
                os.remove(full)
            except OSError:
                pass
            return None
        dur = int(max_dur)
    if dur < min_sec or (expected_duration and dur < _expected_range(expected_duration)[0]):
        try:
            os.remove(full)
        except OSError:
            pass
        return None
    tags.clear_cache()
    return full
