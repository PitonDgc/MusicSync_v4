"""Генератор ежедневных подборок (ТЗ 10.4).

Потокобезопасен: одновременно выполняется не более одной генерации дня.
Каждая секция (треки/альбом/исполнитель) изолирована — падение одной
не ломает остальные. Статусы дня: pending/generating/ready/partial/failed.
"""
import datetime
import json
import os
import random
import re
import shutil
import threading
import time

import services
import tags
import webdl

from . import cache
from . import categories
from . import config as selections_config
from . import db as sdb
from . import keys
from . import lang
from . import live
from .constraints import build_exclusion, build_track_exclusion, find_similar_library_artist
from .models import STATUS_FAILED, STATUS_GENERATING, STATUS_PARTIAL, STATUS_READY
from .providers import bandcamp, deezer, fallback, resolver, wikipedia

_ACTIVE = set()
_WORKER_LOCK = threading.BoundedSemaphore(1)


def today_str():
    return datetime.date.today().isoformat()


def active_dates():
    return sorted(_ACTIVE)


def start_generation(date):
    """Запускает генерацию дня в фоновом потоке. Возвращает статус."""
    date = date or today_str()
    if date in _ACTIVE:
        return {"status": "running", "date": date}
    if not _WORKER_LOCK.acquire(blocking=False):
        return {"status": "busy", "date": date}
    _ACTIVE.add(date)

    def run():
        try:
            generate_day(date)
        finally:
            _ACTIVE.discard(date)
            _WORKER_LOCK.release()

    threading.Thread(target=run, daemon=True).start()
    return {"status": "started", "date": date}


def generate_day(date):
    sdb.upsert_day(date, status=STATUS_GENERATING,
                   generated_at=datetime.datetime.now().isoformat(timespec="seconds"),
                   error=None)
    live.emit_updated(day=date)
    try:
        results = []
        for fn in (_generate_tracks, _generate_album, _generate_artist):
            try:
                results.append(fn(date))
            except Exception as exc:
                print(f"[selections] {date} {fn.__name__}: {exc}")
                results.append({"ok": False, "complete": False})
        any_ok = any(r["ok"] for r in results)
        all_ok = all(r["ok"] for r in results)
        all_complete = all(r["complete"] for r in results)
        if all_ok and all_complete:
            status = STATUS_READY
        elif any_ok:
            status = STATUS_PARTIAL
        else:
            status = STATUS_FAILED
        if status != STATUS_READY:
            _names = {0: "треки", 1: "альбом", 2: "исполнитель"}
            parts = []
            for i, r in enumerate(results):
                name = _names.get(i, str(i))
                if not r["ok"]:
                    parts.append(name)
                elif not r["complete"]:
                    cnt, tgt = r.get("count"), r.get("target")
                    if cnt is not None:
                        parts.append(f"{name} {cnt} из {tgt}")
                    else:
                        parts.append(name)
            error = "Сформировано не полностью: " + ", ".join(parts)
        else:
            error = None
        sdb.upsert_day(date, status=status, error=error)
    except Exception as exc:
        print(f"[selections] {date}: {exc}")
        sdb.upsert_day(date, status=STATUS_FAILED, error=str(exc))
    finally:
        live.emit_updated(day=date)


# ===== Общие хелперы =====

def date_folder(date):
    """Папка дня «ДД_ММ» (например 26_02)."""
    d = datetime.date.fromisoformat(str(date))
    return f"{d.day:02d}_{d.month:02d}"


def day_dir(date):
    """Полный путь к папке дня внутри корневой папки подборок."""
    return os.path.join(selections_config.staging_dir(), date_folder(date))


def _real_duration(path):
    """Реальная длительность файла из тегов (для entries/БД)."""
    if not path:
        return 0
    try:
        return int(tags.read_tags(path).get("duration") or 0)
    except Exception:
        return 0


def _entry_dict(cand, local, src):
    return {
        "title": cand.title, "artist": cand.artist, "album": cand.album or "",
        "duration": _real_duration(local) or cand.duration or 0,
        "year": cand.year or 0,
        "cover_url": cand.cover_url or "", "source_url": src,
        "local_path": local,
    }


def _preload_track(cand, album="", target_dir=None):
    """Предзагружает полный трек в staging через поиск.
    Возвращает (local_path, source_url)."""
    cfg = selections_config.load()
    try:
        url = resolver.resolve_url(
            cand.artist, cand.title,
            expected_duration=cand.duration or 0,
            timeout=cfg["resolve_timeout"],
            album=album or (cand.album or ""),
        )
    except Exception:
        url = None
    if not url:
        return "", ""
    return _preload_url(url, cand, cfg, target_dir)


def _preload_url(url, cand, cfg=None, target_dir=None):
    """Предзагружает трек по готовому URL (без поиска).
    Возвращает (local_path, source_url)."""
    cfg = cfg or selections_config.load()
    path = resolver.download_to_staging(
        url, cand.artist, cand.title, cand.cover_url or "",
        expected_duration=cand.duration or 0,
        timeout=cfg["download_timeout"],
        target_dir=target_dir,
    )
    return path or "", url


def _preload_all(tracks, album="", cap=0, target_dir=None):
    """Предзагружает треки, пока не наберётся cap успешных (или конец списка).

    Возвращает (entries, used_keys). В отличие от старого поведения, сюда
    попадают только успешно скачанные треки — пустых entries не бывает."""
    entries = []
    used = []
    for t in tracks:
        if cap and len(entries) >= cap:
            break
        local, src = _preload_track(t, album, target_dir)
        if not local:
            continue
        entries.append(_entry_dict(t, local, src))
        used.append(t.key)
    return entries, used


def _norm_ws(s):
    import re
    return re.sub(r"[\W_]+", "", (s or "").casefold())


def _dur_ok(d1, d2, tol=0.5):
    if not d1 or not d2:
        return True
    return d1 * (1 - tol) <= d2 <= d1 * (1 + tol)


def _tracks_artist(tracks):
    """Самый частый исполнитель среди треков (для проверки альбома)."""
    from collections import Counter
    c = Counter((t.get("artist") or "").strip() for t in tracks if (t.get("artist") or "").strip())
    return c.most_common(1)[0][0] if c else ""


def _artist_contains(artist, other):
    a, b = _norm_ws(artist), _norm_ws(other)
    return bool(a and b) and (a == b or a in b or b in a)


def _match_album_tracks(deezer_tracks, ytm_tracks):
    """Выравнивает треки Deezer на треки YTM-альбома.

    Сначала по позиции (порядок обычно совпадает), при несовпадении — по
    нормализованному названию. Длительность сверяется с допуском.
    Возвращает список пар (deezer_track, ytm_track) — только сошедшиеся."""
    if len(ytm_tracks) == len(deezer_tracks):
        pairs = [
            (dt, ytm_tracks[i]) for i, dt in enumerate(deezer_tracks)
            if _dur_ok(dt.duration or 0, ytm_tracks[i].get("duration") or 0)
        ]
        if len(pairs) == len(deezer_tracks):
            return pairs
    pairs, used = [], set()
    for dt in deezer_tracks:
        for i, yt in enumerate(ytm_tracks):
            if i in used:
                continue
            if not _dur_ok(dt.duration or 0, yt.get("duration") or 0):
                continue
            if _norm_ws(dt.title) == _norm_ws(yt.get("title") or ""):
                used.add(i)
                pairs.append((dt, yt))
                break
    return pairs


def _try_full_album(cand, tracks, target_dir=None):
    """Пытается скачать ПОЛНЫЙ альбом из одного источника.

    Источники по порядку: YouTube Music (OLAK-плейлист), Bandcamp
    (страница альбома). Возвращает (entries, used_keys) или None, если
    собрать полный альбом не удалось. При неудаче скачанные файлы
    удаляются из staging."""
    cfg = selections_config.load()
    try:
        albums = webdl.search_album(f"{cand.artist} {cand.title}", limit=8)
    except Exception:
        albums = []
    fetchers = []
    for a in albums:
        def _ytm(a=a):
            return webdl.search_album_playlist(a["olak"])
        fetchers.append(_ytm)
    try:
        bc_urls = bandcamp.search_album(cand.artist, cand.title, limit=4)
    except Exception:
        bc_urls = []
    for url in bc_urls:
        def _bc(url=url):
            return webdl.playlist_tracks(url)
        fetchers.append(_bc)

    want_n = len(tracks)
    for fetch in fetchers:
        try:
            ytm = fetch()
        except Exception:
            ytm = []
        if not ytm:
            continue
        if not (5 <= len(ytm) <= 30):
            continue
        if not _artist_contains(cand.artist, _tracks_artist(ytm)):
            continue
        pairs = _match_album_tracks(tracks, ytm)
        if len(pairs) != want_n:
            continue
        entries, ok = [], True
        for dt, yt in pairs:
            local, src = _preload_url(yt.get("url") or "", dt, cfg, target_dir)
            if not local:
                ok = False
                break
            entries.append(_entry_dict(dt, local, src))
        if not ok:
            for e in entries:
                delete_staged(e["local_path"])
            continue
        return entries, [dt.key for dt, _yt in pairs]
    return None


def _unique_target(root, stem, ext):
    target = os.path.join(root, stem + ext)
    n = 2
    while os.path.exists(target):
        target = os.path.join(root, f"{stem} ({n}){ext}")
        n += 1
    return target


def _move_file_to_library(local_path, artist, title):
    """Перемещает файл из staging в библиотеку. Возвращает rel-путь или None."""
    try:
        src = _validate_staging_path(local_path)
        stem = re_sub(f"{artist or 'Unknown'} - {title or 'Track'}")
        ext = os.path.splitext(src)[1].lower() or ".mp3"
        target = _unique_target(services.MUSIC_ROOT, stem, ext)
        shutil.move(src, target)
        return os.path.relpath(target, services.MUSIC_ROOT).replace(os.sep, "/")
    except Exception as exc:
        print(f"[selections] move file: {exc}")
        return None


def _move_to_library(track_id, date, local_path, artist, title):
    """Переносит предзагруженный трек в общую библиотеку и обновляет кеш."""
    try:
        rel = _move_file_to_library(local_path, artist, title)
        if rel is None:
            return None
        sdb.update_track(track_id, local_path="", downloaded=1)
        admin = services.admin_uid()
        if admin is not None:
            services._run_scan("selections-download", admin)
        live.emit_updated(day=date)
        return rel
    except Exception as exc:
        print(f"[selections] move {track_id}: {exc}")
        return None


def download_album(date):
    """Переносит все предзагруженные треки альбома в библиотеку одним сканом."""
    row = sdb.get_album(date)
    if row is None:
        return 0
    try:
        tracks = json.loads(row["tracks_json"] or "[]")
    except (ValueError, TypeError):
        tracks = []
    moved = 0
    for t in tracks:
        lp = t.get("local_path") or ""
        if not lp:
            continue
        if _move_file_to_library(lp, t.get("artist") or "", t.get("title") or ""):
            t["local_path"] = ""
            moved += 1
    if moved:
        sdb.update_album_tracks(date, tracks)
        admin = services.admin_uid()
        if admin is not None:
            services._run_scan("selections-download", admin)
        live.emit_updated(day=date)
    return moved


def download_artist(date):
    """Переносит все предзагруженные треки исполнителя в библиотеку одним сканом."""
    row = sdb.get_artist(date)
    if row is None:
        return 0
    try:
        tracks = json.loads(row["tracks_json"] or "[]")
    except (ValueError, TypeError):
        tracks = []
    moved = 0
    for t in tracks:
        lp = t.get("local_path") or ""
        if not lp:
            continue
        if _move_file_to_library(lp, t.get("artist") or "", t.get("title") or ""):
            t["local_path"] = ""
            moved += 1
    if moved:
        sdb.update_artist_tracks(date, tracks)
        admin = services.admin_uid()
        if admin is not None:
            services._run_scan("selections-download", admin)
        live.emit_updated(day=date)
    return moved


def _validate_staging_path(path):
    """Проверяет, что путь лежит внутри staging-папки, и возвращает его."""
    if not path:
        raise ValueError("Нет файла")
    full = os.path.normpath(path)
    root = os.path.realpath(selections_config.staging_dir())
    real = os.path.realpath(full)
    if os.path.commonpath([root, real]) != root:
        raise ValueError("Путь вне staging")
    if not os.path.isfile(real):
        raise ValueError("Файл не найден")
    return real


def re_sub(stem):
    import re
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip().rstrip(".")[:80] or "Track"


def delete_staged(local_path):
    try:
        f = _validate_staging_path(local_path)
        os.remove(f)
    except Exception:
        pass


def sweep_short_staged():
    """Удаляет из staging обрезанные файлы (30-сек превью и т.п.)."""
    min_sec = selections_config.load()["min_track_seconds"]
    if not min_sec:
        return
    root = selections_config.staging_dir()
    now = time.time()
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            if now - st.st_mtime < 120:
                continue
            try:
                dur = tags.read_tags(full).get("duration") or 0
            except Exception:
                dur = 0
            if not dur:
                dur = int(st.st_size / 16000.0)
            if dur and dur < min_sec:
                try:
                    os.remove(full)
                except OSError:
                    pass


def sweep_orphan_staged(max_age_hours=24):
    """Удаляет из staging файлы, не упомянутые в БД подборок.

    Осиротевшие файлы (скачаны, но не попали ни в selection_tracks.local_path,
    ни в tracks_json альбомов/исполнителей) удаляются, если им больше
    max_age_hours — чтобы не снести файлы, которые ещё пишутся или ещё не
    записаны в БД генерацией."""
    root = selections_config.staging_dir()
    now = time.time()
    keep = set()
    try:
        for r in sdb.db.query("SELECT local_path FROM selection_tracks WHERE local_path!=''"):
            if r["local_path"]:
                keep.add(os.path.normpath(r["local_path"]))
        for table in ("selection_albums", "selection_artists"):
            for r in sdb.db.query(f"SELECT tracks_json FROM {table}"):
                for t in json.loads(r["tracks_json"] or "[]"):
                    if t.get("local_path"):
                        keep.add(os.path.normpath(t["local_path"]))
    except Exception as exc:
        print(f"[selections] sweep orphan: {exc}")
        return
    removed = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            full = os.path.normpath(os.path.join(dirpath, fn))
            if full in keep:
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            if now - st.st_mtime < max_age_hours * 3600:
                continue
            try:
                os.remove(full)
                removed += 1
            except OSError:
                pass
    if removed:
        print(f"[selections] sweep: осиротевших файлов удалено: {removed}")


# ===== Секция: треки дня =====

_JUNK_RE = re.compile(
    r"(?i)"
    r"\b(remix|remaster(?:ed)?|reimagined|karaoke|acoustic|lives?|cover(?:s)?|"
    r"instrumental|mashup|megamix|extended (?:mix|version|edit)|radio edit)\b"
    r"|\b(sleep(?:ing)?|meditation|relax(?:ing|ation)?|healing|solfeggio|"
    r"binaural|white noise|rain sounds?|ocean sounds?|nature sounds?)\b"
    r"|\b\d+\s*(?:hz|hertz)\b"
    r"|\b(new releases?|straight from the studio|compilation|playlist|"
    r"top hits|greatest hits|the best of|best of|top \d+\s+songs?)\b"
)


def _is_junk_text(text):
    return bool(_JUNK_RE.search(text or ""))


def _is_junk_track(cand):
    return _is_junk_text(f"{cand.artist or ''} {cand.title or ''} {cand.album or ''}")


def _collect_similar_artists(excl, n=3):
    names = list(excl.library_artists)
    random.shuffle(names)
    names = names[:12]
    out, seen = [], set()
    for name in names:
        if len(out) >= n:
            break
        for a in deezer.search_artists(name, limit=3):
            if a is None or a.key in seen or a.key in excl.artists:
                continue
            if _is_junk_text(a.name):
                continue
            seen.add(a.key)
            a.similar_to = name
            a.category = "similar"
            out.append(a)
            break
    return out


def _collect_track_candidates(excl, target):
    candidates = []
    seen = set()

    def add(c):
        if c is None or c.key in seen:
            return
        if not excl.allows_track(c):
            return
        if _is_junk_track(c):
            return
        seen.add(c.key)
        candidates.append(c)

    for c in deezer.get_popular_tracks(limit=50):
        if c:
            c.category = "popular"
            add(c)
    cur_year = datetime.date.today().year
    for alb in deezer.get_new_releases(limit=20)[:6]:
        if not (alb.year and alb.year >= cur_year - 1):
            continue
        for c in deezer.get_album_tracks(alb.deezer_id or 0)[:3]:
            if c:
                c.category = "new"
                add(c)
    for a in _collect_similar_artists(excl, n=6):
        if a.fans is not None and a.fans >= 2000000:
            cat = "legend"
        elif a.fans is not None and a.fans < 300000:
            cat = "underrated"
        elif a.similar_to:
            cat = "similar"
        else:
            cat = "rising"
        for c in deezer.get_artist_top_tracks(a.deezer_id or 0, limit=5):
            if c:
                c.category = cat
                c.artist_key = a.key
                add(c)
    if len(candidates) < target:
        for q in ("top hits", "best songs", "greatest hits", "rock hits", "90s hits"):
            for c in fallback.itunes_track_candidates(q, limit=20):
                if c:
                    c.category = "random"
                    add(c)
    return lang.filter_tracks(candidates)


def _select_tracks(candidates, n, cfg):
    weights = cfg["category_weights"]
    by_cat = {}
    for c in candidates:
        by_cat.setdefault(c.category, []).append(c)

    # Квоты категорий методом наибольшего остатка (сумма = n).
    quotas = {}
    if weights:
        raw = {cat: n * w for cat, w in weights.items()}
        floors = {cat: int(r) for cat, r in raw.items()}
        rem = n - sum(floors.values())
        for cat in sorted(raw, key=lambda c: raw[c] - floors[c], reverse=True):
            if rem <= 0:
                break
            floors[cat] += 1
            rem -= 1
        quotas = floors
    else:
        quotas = {"random": n}

    max_per_artist = max(1, int(cfg.get("max_tracks_per_artist_per_day", 1)))
    artist_count = {}
    chosen = []
    chosen_keys = set()

    def pick_from(pool):
        for c in pool:
            ak = keys.artist_key(c.artist)
            if c.key in chosen_keys:
                continue
            if artist_count.get(ak, 0) >= max_per_artist:
                continue
            chosen.append(c)
            chosen_keys.add(c.key)
            artist_count[ak] = artist_count.get(ak, 0) + 1
            return True
        return False

    for cat, q in quotas.items():
        pool = list(by_cat.get(cat, []))
        random.shuffle(pool)
        filled = sum(1 for c in chosen if c.category == cat)
        while filled < q:
            if not pick_from(pool):
                break
            filled += 1

    rest = [c for lst in by_cat.values() for c in lst]
    random.shuffle(rest)
    while len(chosen) < n and pick_from(rest):
        pass
    return chosen[:n]


def _order_rest(rest, cfg):
    """Упорядочивает запасных кандидатов по весам категорий (внутри — случайно).

    Используется для «добора» треков, когда часть выбранных не удалось
    предзагрузить: сначала пробуются более приоритетные категории."""
    weights = cfg["category_weights"]
    by_cat = {}
    for c in rest:
        by_cat.setdefault(c.category, []).append(c)
    cats = sorted(by_cat, key=lambda cat: weights.get(cat, 0) if weights else 0,
                  reverse=True)
    ordered = []
    for cat in cats:
        pool = list(by_cat[cat])
        random.shuffle(pool)
        ordered.extend(pool)
    return ordered


def _generate_tracks(date):
    cfg = selections_config.load()
    n = cfg["tracks_per_day"]
    tdir = day_dir(date)
    excl = build_track_exclusion()
    candidates = _collect_track_candidates(excl, n * 3)
    if not candidates:
        return {"ok": False, "complete": False, "count": 0, "target": n}

    chosen = _select_tracks(candidates, n, cfg)
    chosen_keys = {c.key for c in chosen}
    rest = _order_rest([c for c in candidates if c.key not in chosen_keys], cfg)

    # «Добираем» до n: проходим по выбранным + запасным, пока не наберём
    # успешно предзагруженных треков или не исчерпаем пул.
    max_per_artist = max(1, int(cfg.get("max_tracks_per_artist_per_day", 1)))
    artist_count = {}
    entries = []
    for cand in list(chosen) + rest:
        if len(entries) >= n:
            break
        ak = keys.artist_key(cand.artist)
        if artist_count.get(ak, 0) >= max_per_artist:
            continue
        local, src = "", cand.source_url or ""
        if cfg["auto_preload"]:
            local, src = _preload_track(cand, target_dir=tdir)
        if not local:
            continue
        artist_count[ak] = artist_count.get(ak, 0) + 1
        entries.append((cand, local, src))

    if not entries:
        return {"ok": False, "complete": False, "count": 0, "target": n}

    sdb.clear_tracks(date)
    discovery = max(entries, key=lambda e: e[0].popularity or 0)
    used = []
    used_artists = []
    pos = 0
    for cand, local, src in entries:
        sdb.insert_track(
            date, pos, cand.key == discovery[0].key, categories.label(cand.category),
            cand, local_path=local, source_url=src, source=cand.source,
            duration=_real_duration(local) or cand.duration or 0,
            extra={"preview_url": cand.preview_url or ""},
        )
        used.append(cand.key)
        used_artists.append(keys.artist_key(cand.artist))
        live.emit_progress(date, "tracks", pos + 1, n, cand.title)
        pos += 1

    cache.record_day(date, used, used_artists, [])
    complete = not cfg["auto_preload"] or len(entries) == n
    return {"ok": len(entries) > 0, "complete": complete,
            "count": len(entries), "target": n}


# ===== Секция: альбом дня =====

def _iter_album_candidates(excl):
    pools = [deezer.get_popular_albums(30), deezer.get_new_releases(20)]
    pools.append(fallback.itunes_album_candidates("top albums", limit=15))
    seen = set()
    for pool in pools:
        for cand in pool:
            if cand is None or cand.key in seen:
                continue
            seen.add(cand.key)
            if not excl.allows_album(cand):
                continue
            year = cand.year or 0
            cur = datetime.date.today().year
            cand.category = "new" if year >= cur - 1 else "popular"
            yield cand


def _generate_album(date):
    cfg = selections_config.load()
    min_tracks = cfg["album_min_tracks"]
    max_tracks = cfg.get("album_max_tracks", 30)
    excl = build_exclusion()
    cands = list(_iter_album_candidates(excl))
    for cand in cands:
        tracks = cand.tracks
        if not tracks:
            if cand.collection_id:
                tracks = fallback.itunes_collection_tracks(cand.collection_id)
            else:
                tracks = deezer.get_album_tracks(cand.deezer_id or 0)
        tracks = [t for t in tracks if excl.allows_track(t)]
        tracks = lang.filter_tracks(tracks)
        for t in tracks:
            t.cover_url = t.cover_url or cand.cover_url or ""
        if len(tracks) < min_tracks:
            continue
        if len(tracks) > max_tracks:
            tracks = tracks[:max_tracks]

        # Tier 1: полный альбом с YouTube Music (все треки из одного OLAK).
        result = _try_full_album(cand, tracks, day_dir(date))
        if result is None:
            # Tier 2: по-трековый поиск по каждому треку альбома.
            entries, used = [], []
            failed = False
            for t in tracks:
                local, src = _preload_track(t, cand.title or "", day_dir(date))
                if not local:
                    failed = True
                    break
                entries.append(_entry_dict(t, local, src))
                used.append(t.key)
            if failed:
                for e in entries:
                    delete_staged(e["local_path"])
                continue
        else:
            entries, used = result

        if len(used) < min_tracks:
            for e in entries:
                delete_staged(e["local_path"])
            continue

        sdb.set_album(date, cand.key, cand.title, cand.artist, cand.year, "",
                      cand.cover_url or "", cand.source_url or "",
                      entries, categories.label(cand.category))
        cache.record_day(date, used, [keys.artist_key(cand.artist)], [cand.key])
        live.emit_progress(date, "album", len(used), len(used), cand.title)
        return {"ok": True, "complete": True}
    return {"ok": False, "complete": False}


# ===== Секция: исполнитель дня =====

def _iter_artist_candidates(excl):
    pool = list(deezer.get_popular_artists(30))
    pool += _collect_similar_artists(excl, 3)
    pool += fallback.itunes_artist_candidates("top artists", limit=15)
    seen = set()
    for cand in pool:
        if cand is None or cand.key in seen:
            continue
        seen.add(cand.key)
        if not excl.allows_artist(cand):
            continue
        similar_to = find_similar_library_artist(cand.name)
        in_chart = cand.deezer_id is not None
        cand.category = categories.assign_artist_category(
            cand.name, similar_to, cand.fans, None, None, in_chart,
            datetime.date.today().year,
        )
        cand.similar_to = similar_to
        yield cand


def _generate_artist(date):
    cfg = selections_config.load()
    max_tracks = cfg["artist_max_tracks"]
    min_tracks = min(5, max_tracks)
    excl = build_exclusion()
    cands = list(_iter_artist_candidates(excl))
    for cand in cands:
        bio = wikipedia.get_artist_bio(cand.name) or {}
        if cand.category in ("underrated", "rising", "random") and \
                categories.is_foreign(bio.get("country") or ""):
            cand.category = "foreign"

        top = (deezer.get_artist_top_tracks(cand.deezer_id, limit=max_tracks)
               if cand.deezer_id
               else fallback.itunes_artist_top_tracks(cand.name, limit=max_tracks))
        top = [t for t in top if excl.allows_track(t)]
        top = lang.filter_tracks(top)
        if len(top) < min_tracks:
            continue

        entries, used = _preload_all(top, cap=max_tracks, target_dir=day_dir(date))
        if len(used) < min_tracks:
            for e in entries:
                delete_staged(e["local_path"])
            continue

        sdb.set_artist(
            date, cand.key, cand.name,
            (bio.get("description") or ""), bio.get("country") or "",
            bio.get("genres") or [], cand.image_url or bio.get("image_url") or "",
            categories.label(cand.category, cand.similar_to),
            entries,
        )
        cache.record_day(date, used, [cand.key], [])
        live.emit_progress(date, "artist", len(used), len(used), cand.name)
        return {"ok": True, "complete": True}
    return {"ok": False, "complete": False}


# ===== Планировщик =====

def ensure_days():
    """Создаёт строки дней на сегодня/завтра и запускает генерацию
    для pending/generating (автопродолжение после перезапуска).
    Сегодняшний день генерируется в первую очередь."""
    cfg = selections_config.load()
    today = datetime.date.today()
    start = today.isoformat()
    end = (today + datetime.timedelta(days=cfg["preload_days"])).isoformat()
    sdb.ensure_days(start, end)

    limit = cfg["history_days"] + cfg["preload_days"] + 1
    pending = [
        r for r in sdb.list_days(limit=limit)
        if start <= r["date"] and r["status"] in ("pending", "generating")
    ]
    pending.sort(key=lambda r: r["date"] != today.isoformat())
    for row in pending:
        start_generation(row["date"])

    cutoff = (today - datetime.timedelta(days=cfg["history_days"])).isoformat()
    sdb.prune_days(cutoff)

    _sweep_staged_once()


_LAST_SWEEP = [0.0]


def _sweep_staged_once(interval=300):
    """Периодически чистит staging (не чаще interval с)."""
    now = time.time()
    if now - _LAST_SWEEP[0] < interval:
        return
    _LAST_SWEEP[0] = now
    try:
        sweep_short_staged()
    except Exception as exc:
        print(f"[selections] sweep: {exc}")
    try:
        sweep_orphan_staged()
    except Exception as exc:
        print(f"[selections] sweep orphan: {exc}")


def scheduler_loop():
    while True:
        try:
            ensure_days()
        except Exception as exc:
            print(f"[selections] scheduler: {exc}")
        time.sleep(60)
