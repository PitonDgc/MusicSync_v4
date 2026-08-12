"""Поиск и скачивание треков из интернета через yt-dlp.

Поиск идёт по цепочке источников (PROVIDERS): пробуем по порядку.
YouTube Music — первый (resolve): его плоские результаты доразрешаются
в полную метадату (исполнитель/название/длительность) и гарантированно
играбельны. Для «плоских» источников (SoundCloud, YouTube) результаты
проверяются на воспроизводимость (--get-url) и непроигрываемые (DRM и т.п.)
отсеиваются; если у источника не осталось ни одного играбельного —
переходим к следующему. Ранжирование добавляет мягкий языковой приоритет:
результаты на том же письме, что и запрос (латиница/кириллица), получают
небольшое преимущество, но не вытесняются жёстко.
"""
import json
import os
import re
import glob
import time
import difflib
import tempfile
import subprocess
import urllib.parse
import urllib.request
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import tags
import metainfo

YTDLP = "yt-dlp"

FFMPEG_CANDIDATES = (
    r"C:\Users\Piton\Downloads\ffmpeg\bin\ffmpeg.exe",
    "ffmpeg",
)

# Цепочка источников: (имя, префикс, режим). flat — поиск и фильтр по
# воспроизводимости; resolve — поиск + доразрешение каждого результата;
# yandex — поиск через API Яндекс Музыки (требует токен в конфиге);
# bandcamp — поиск страниц треков (DuckDuckGo) + доразрешение; archiveorg —
# поиск прямых аудиофайлов через advancedsearch API archive.org.
PROVIDERS = (
    ("Яндекс Музыка", "", "yandex"),
    ("YouTube Music", "ytmsearch", "resolve"),
    ("SoundCloud", "scsearch{limit}:", "flat"),
    ("YouTube", "ytsearch{limit}:", "flat"),
    ("Bandcamp", "", "bandcamp"),
    ("Archive.org", "", "archiveorg"),
)

SEARCH_LIMIT = 6

# Кэш проверки воспроизводимости: url -> {"ts", "playable", "direct"}.
PLAYABLE_CACHE = {}
# Флаг играбельности живёт дольше (повторные поиски), прямая ссылка — меньше
# (URL-ы SoundCloud истекают через ~15 минут).
CACHE_TTL_PLAYABLE = 30 * 60
CACHE_TTL_DIRECT = 10 * 60

CHECK_TIMEOUT = 20

# Общий лимит времени на поиск: медленные источники (YouTube Music через
# бесплатный прокси) не должны держать весь запрос дольше этого.
SEARCH_DEADLINE = 60

# Результаты длиннее этой границы отбрасываются (обычно это live-версии).
MAX_DURATION = 20 * 60

INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Публичный ключ веб-клиента YouTube Music (используется, например,
# ytmusicapi). Нужен только для поиска альбома как плейлиста OLAK.
_YT_REMIX_KEY = "AIzaSyA8eiZmM1FaDVjRy-df2KTyQ_vz_yYM39w"
_YT_REMIX_BASE = "https://music.youtube.com/youtubei/v1/"
_YT_REMIX_CLIENT = {
    "clientName": "WEB_REMIX",
    "clientVersion": "1.20240801.01.00",
    "hl": "en",
    "gl": "RU",
}
# Префикс id альбомных плейлистов YouTube Music.
OLAK_PREFIX = "OLAK5uy_"

# Разделители «Исполнитель - Название» в одной строке.
TITLE_SEP = re.compile(r"\s+(?:[-–—]|ft\.?|feat\.?|featuring)\s+")


def find_ffmpeg_dir():
    """Возвращает директорию с ffmpeg или None (найден в PATH / не найден)."""
    for cand in FFMPEG_CANDIDATES:
        try:
            if os.path.isfile(cand):
                return os.path.dirname(cand)
            if cand == "ffmpeg":
                subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=10)
                return None
        except Exception:
            continue
    return None


# --- Прокси для YouTube Music (и остальных yt-dlp-источников) -------------
#
# Можно задать статический прокси (webdl.proxy) либо включить авто-ротацию:
# webdl.proxy_list_url — адрес текстового списка прокси (строки «ip:port»
# или «scheme://ip:port»). Сервис сам скачивает список, находит рабочий
# прокси (HTTP-запрос к webdl.proxy_test_url) и кэширует его на
# webdl.proxy_ttl секунд. Если выбранный прокси перестаёт работать —
# он сбрасывается и при следующем запросе подбирается новый.
#
# Если proxy_list_url не задан в конфиге, используются списки по умолчанию.
# Прокси применяется ТОЛЬКО к заблокированным хостам YouTube (остальные
# источники ходят напрямую — они в прокси не нуждаются и так быстрее).
DEFAULT_PROXY_SOURCES = (
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    "https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=10000&country=all&ssl=yes&anonymity=all",
)

_PROXY_STATE = {"current": "", "checked": 0.0, "fetching": False, "lock": threading.Lock()}


def _webdl_cfg():
    try:
        from services import load_config
        cfg = load_config() or {}
    except Exception:
        cfg = {}
    return cfg.get("webdl", {}) or {}


def _static_proxy():
    return (_webdl_cfg().get("proxy") or "").strip()


def _auto_proxy_enabled():
    cfg = _webdl_cfg()
    return bool((cfg.get("proxy_list_url") or cfg.get("proxy") or "").strip())


def _needs_proxy(args):
    """Прокси нужен только для заблокированных хостов YouTube."""
    blob = " ".join(args or []).lower()
    return any(h in blob for h in (
        "youtube.com", "music.youtube.com", "youtu.be",
        "ytsearch", "ytmsearch",
    ))


def _yt_player_args(args):
    """Для YouTube используем android-клиент: он обходит бот-проверку
    «Sign in to confirm» на прокси-IP (остальные клиенты требуют PO-токен
    или JS-рантайм, которых на прокси нет)."""
    blob = " ".join(args or []).lower()
    if any(h in blob for h in ("youtube", "ytsearch", "ytmsearch", "youtu.be")):
        return [*args, "--extractor-args", "youtube:player_client=android"]
    return list(args)


def _fetch_proxy_list(sources, timeout=15):
    """Скачивает список(и) прокси, сливает и дедуплицирует.

    sources — строка (один url) или кортеж url. Возвращает нормированные
    url («scheme://ip:port»)."""
    if isinstance(sources, str):
        sources = (sources,)
    seen, out = set(), []
    for src in sources:
        try:
            req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
        except Exception:
            continue
        for line in text.splitlines():
            line = line.strip().lower()
            if not line or line.startswith("#"):
                continue
            if line.startswith(("http://", "https://", "socks4://", "socks5://")):
                cand = line
            elif re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}:\d{2,5}", line):
                cand = "http://" + line
            else:
                continue
            if cand not in seen:
                seen.add(cand)
                out.append(cand)
    return out


def _test_proxy(proxy_url, target, timeout=6):
    """Проверяет, что через прокси открывается target (код < 500)."""
    try:
        handler = urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
        opener = urllib.request.build_opener(handler)
        req = urllib.request.Request(target, headers={"User-Agent": "Mozilla/5.0"})
        with opener.open(req, timeout=timeout) as resp:
            resp.read(1024)
            return resp.status < 500
    except Exception:
        return False


def _find_working_proxy(proxies, target, max_try=40, timeout=6):
    """Ищет первый рабочий прокси, проверяя до max_try параллельно."""
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(_test_proxy, p, target, timeout): p for p in proxies[:max_try]}
        for f in as_completed(futs):
            if f.result():
                return futs[f]
    return ""


def _proxy_sources():
    cfg = _webdl_cfg()
    custom = (cfg.get("proxy_list_url") or "").strip()
    return custom or DEFAULT_PROXY_SOURCES


def _fetch_proxy_worker(cfg):
    target = cfg.get("proxy_test_url") or "https://music.youtube.com"
    max_try = int(cfg.get("proxy_max") or 40)
    try:
        proxies = _fetch_proxy_list(_proxy_sources())
        found = _find_working_proxy(proxies, target, max_try) if proxies else ""
    except Exception:
        found = ""
    with _PROXY_STATE["lock"]:
        _PROXY_STATE["current"] = found
        _PROXY_STATE["checked"] = time.monotonic()
        _PROXY_STATE["fetching"] = False


def _auto_proxy():
    """Возвращает текущий рабочий прокси; при устаревшем/отсутствующем —
    запускает фоновый подбор и возвращает пустую строку (запрос не ждёт)."""
    if not _auto_proxy_enabled():
        return ""
    ttl = float(_webdl_cfg().get("proxy_ttl") or 600)
    now = time.monotonic()
    with _PROXY_STATE["lock"]:
        cur, checked, fetching = (
            _PROXY_STATE["current"], _PROXY_STATE["checked"], _PROXY_STATE["fetching"]
        )
    if cur and now - checked < ttl:
        return cur
    if fetching:
        return cur  # фон уже подбирает — не дублируем
    with _PROXY_STATE["lock"]:
        _PROXY_STATE["fetching"] = True
    threading.Thread(target=_fetch_proxy_worker, args=(_webdl_cfg(),), daemon=True).start()
    return cur


def _get_proxy():
    static = _static_proxy()
    if static:
        return static
    return _auto_proxy()


def _invalidate_proxy():
    with _PROXY_STATE["lock"]:
        _PROXY_STATE["current"] = ""
        _PROXY_STATE["checked"] = 0.0


def _prewarm_proxy():
    """Запускает фоновый подбор прокси при старте процесса (не блокирует)."""
    if _static_proxy():
        return
    _auto_proxy()


_YANDEX_CLIENT = {"client": None}


def _yandex_token():
    tok = os.environ.get("YANDEX_MUSIC_TOKEN", "")
    if tok:
        return tok
    try:
        from services import load_config
        cfg = load_config()
        return cfg.get("webdl", {}).get("yandex_token") or ""
    except Exception:
        return ""


def _yandex_client():
    """Лениво создаёт (и кэширует) авторизованный клиент Яндекс Музыки.

    Возвращает None, если токен не настроен или инициализация не удалась
    (библиотека недоступна, токен невалиден, сетевые проблемы)."""
    token = _yandex_token()
    if not token:
        return None
    cached = _YANDEX_CLIENT.get("client")
    if cached is not None:
        return cached
    try:
        from yandex_music import Client
        client = Client(token).init()
        _YANDEX_CLIENT["client"] = client
        return client
    except Exception:
        return None

def _run(args, timeout=60):
    args = _yt_player_args(args)
    proxy = _get_proxy() if _needs_proxy(args) else ""
    full = ["--proxy", proxy] + args if proxy else args
    p = subprocess.run(
        [YTDLP, *full], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    # Авто-прокси сломался: сбрасываем и пробуем ещё раз со свежим.
    if p.returncode != 0 and _auto_proxy_enabled() and proxy:
        _invalidate_proxy()
        proxy2 = _get_proxy()
        if proxy2 and proxy2 != proxy:
            full2 = ["--proxy", proxy2] + args if proxy2 else args
            p = subprocess.run(
                [YTDLP, *full2], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
    return p


def split_title_parts(title):
    """Возвращает [исполнитель?, название?] из строки «X - Y» (или пусто)."""
    parts = TITLE_SEP.split(title or "", maxsplit=1)
    if len(parts) == 2:
        return [p.strip() for p in parts]
    return []


def split_artist_title(title, artist):
    """Разбивает «Исполнитель - Название» на (исполнитель, название).

    Если исполнитель пуст, вытаскивает его из начала строки названия
    (бывает на сайтах: «Skillet - Hero» без отдельного поля исполнителя)."""
    artist = (artist or "").strip()
    title = (title or "").strip()
    if not artist:
        parts = split_title_parts(title)
        if parts:
            artist, title = parts[0], parts[1]
    return artist, title


def _check_playable(url):
    """Проверяет, отдаёт ли yt-dlp прямую аудиоссылку (трек не DRM).

    Возвращает (playable, direct_url). Результат кэшируется по URL."""
    now = time.monotonic()
    hit = PLAYABLE_CACHE.get(url)
    if hit and now - hit["ts"] < CACHE_TTL_PLAYABLE:
        return hit["playable"], hit.get("direct") or ""
    args = ["--no-playlist", "--no-warnings", "--get-url", "-f", "bestaudio/best"]
    ffmpeg_dir = find_ffmpeg_dir()
    if ffmpeg_dir:
        args += ["--ffmpeg-location", ffmpeg_dir]
    playable, direct = False, ""
    try:
        p = _run(args, timeout=CHECK_TIMEOUT)
        if p.returncode == 0 and p.stdout.strip():
            playable = True
            direct = p.stdout.strip().splitlines()[-1].strip()
    except subprocess.TimeoutExpired:
        pass
    PLAYABLE_CACHE[url] = {"ts": now, "playable": playable, "direct": direct}
    return playable, direct


def _tail_log(log_path):
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            return [l for l in f.read().splitlines() if l.strip()]
    except OSError:
        return []


def _scan_log(log_path, seen, on_progress):
    """Читает новые строки лога yt-dlp, парсит процент и фазу."""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as rf:
            lines = rf.readlines()
    except OSError:
        return seen
    for line in lines[seen:]:
        m = re.search(r"\[download\]\s+([\d.]+)%", line)
        if m and on_progress:
            on_progress("download", float(m.group(1)))
        elif "[ExtractAudio]" in line and on_progress:
            on_progress("postprocess", None)
    return len(lines)


def _run_stream(args, log_path, timeout, on_progress=None, cancel=None):
    """Запускает yt-dlp, вывод пишет в лог-файл; читает прогресс, уважает отмену.

    cancel — словарь {"stop": bool}: при True процесс убивается и поднимается
    RuntimeError. Возвращает код возврата процесса."""
    args = _yt_player_args(args)
    proxy = _get_proxy() if _needs_proxy(args) else ""
    full = ["--proxy", proxy] + args if proxy else args
    with open(log_path, "w", encoding="utf-8", errors="replace") as out:
        p = subprocess.Popen([YTDLP, *full], stdout=out, stderr=subprocess.STDOUT)
        start = time.monotonic()
        seen = 0
        while True:
            if cancel and cancel.get("stop"):
                p.kill()
                p.wait()
                raise RuntimeError("Скачивание отменено")
            if timeout and time.monotonic() - start > timeout:
                p.kill()
                p.wait()
                raise RuntimeError("Таймаут скачивания")
            rc = p.poll()
            if rc is not None:
                break
            seen = _scan_log(log_path, seen, on_progress)
            time.sleep(0.4)
        _scan_log(log_path, seen, on_progress)
        rc = p.wait()
    # Скачивание через авто-прокси не удалось — следующий запрос возьмёт свежий.
    if rc != 0 and _auto_proxy_enabled():
        _invalidate_proxy()
    return rc


def _parse_flat_output(stdout):
    """Превращает вывод `--flat-playlist --dump-json` в список результатов."""
    results = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            j = json.loads(line)
        except ValueError:
            continue
        url = j.get("webpage_url") or j.get("url") or ""
        if not url:
            continue
        duration = int(j.get("duration") or 0)
        if duration and duration > MAX_DURATION:
            continue
        results.append({
            "id": j.get("id"),
            "title": j.get("title") or "",
            "artist": (j.get("artist") or j.get("uploader") or ""),
            "album": j.get("album") or "",
            "duration": duration,
            "thumbnail": j.get("thumbnail") or "",
            "url": url,
            "source": "",
        })
    return results


def _search_flat(prefix, name):
    """Ищет по плоскому источнику (scsearch/ytsearch). Возвращает (results, err)."""
    try:
        p = _run([
            "--dump-json", "--no-playlist", "--skip-download", "--no-warnings",
            "--flat-playlist", prefix,
        ])
    except subprocess.TimeoutExpired:
        return [], f"{name}: таймаут поиска"
    if p.returncode != 0:
        tail = [l for l in (p.stderr or "").splitlines() if l.strip()]
        return [], (tail[-1] if tail else f"{name}: ошибка поиска")
    results = _parse_flat_output(p.stdout)
    for r in results:
        r["source"] = name
    return results, ""


def _filter_playable(results):
    """Оставляет только треки, у которых получается прямая аудиоссылка."""
    if not results:
        return [], 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        flags = list(ex.map(lambda r: _check_playable(r["url"]), results))
    playable, dropped = [], 0
    for r, (ok, _direct) in zip(results, flags):
        if ok:
            playable.append(r)
        else:
            dropped += 1
    return playable, dropped


def _search_ytm(query, limit):
    """Ищет через YouTube Music и доразрешает результаты до полной метадаты.

    Плоский вывод YTM даёт полки/каналы без метадаты, поэтому каждый
    видео-результат дополнительно разрешается через --dump-single-json
    (это же гарантирует играбельность). Возвращает (results, err)."""
    url = "https://music.youtube.com/search?q=" + urllib.parse.quote(query)
    try:
        p = _run([
            "--dump-json", "--no-playlist", "--skip-download", "--no-warnings",
            "--flat-playlist", url,
        ], timeout=25)
    except subprocess.TimeoutExpired:
        return [], "YouTube Music: таймаут поиска"
    if p.returncode != 0:
        tail = [l for l in (p.stderr or "").splitlines() if l.strip()]
        return [], (tail[-1] if tail else "YouTube Music: ошибка поиска")
    ids = []
    for line in p.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            j = json.loads(line)
        except ValueError:
            continue
        vid = j.get("id") or ""
        if not vid:
            continue
        if vid.startswith(("MPRE", "UC", "OLAK", "RD")):  # полки/каналы/плейлисты
            continue
        if not (j.get("title") or "").strip():
            continue
        ids.append(vid)
    # Решаем столько, сколько нужно на выход — не limit*3 (прокси медленный).
    # Все результаты возвращаются целиком, лучшие отберёт общее ранжирование.
    ids = ids[:limit]

    def resolve(vid):
        try:
            p2 = _run([
                "--dump-single-json", "--skip-download", "--no-warnings",
                "--no-playlist", f"https://music.youtube.com/watch?v={vid}",
            ], timeout=20)
        except subprocess.TimeoutExpired:
            return None
        if p2.returncode != 0:
            return None
        try:
            j = json.loads(p2.stdout)
        except ValueError:
            return None
        url2 = j.get("webpage_url") or j.get("url") or ""
        if not url2:
            return None
        duration = int(j.get("duration") or 0)
        if duration and duration > MAX_DURATION:
            return None
        return {
            "id": j.get("id") or vid,
            "title": j.get("title") or "",
            "artist": (j.get("artist") or j.get("uploader") or ""),
            "album": j.get("album") or "",
            "duration": duration,
            "thumbnail": j.get("thumbnail") or "",
            "url": url2,
            "source": "YouTube Music",
        }

    results = []
    with ThreadPoolExecutor(max_workers=min(6, len(ids) or 1)) as ex:
        for r in ex.map(resolve, ids):
            if r:
                results.append(r)
    return results, ""


def _search_yandex(query, limit):
    """Ищет треки через API Яндекс Музыки (нужен токен).

    Возвращает (results, err). Результаты содержат url-префикс "yandex:",
    который распознаёт get_direct() и download(). Без настроенного токена
    источник пропускается (не ошибка), чтобы не рушить цепочку поиска."""
    client = _yandex_client()
    if client is None:
        return [], ""
    try:
        search = client.search(query, type_="track")
    except Exception as exc:
        return [], f"Яндекс Музыка: {exc}"
    tracks = (search.tracks.results if search.tracks else []) or []
    results = []
    for t in tracks[: limit * 3]:
        if not t.id:
            continue
        duration = int((t.duration_ms or 0) / 1000)
        if duration and duration > MAX_DURATION:
            continue
        artists = ", ".join(a.name for a in (t.artists or []))
        album = (t.albums[0].title if t.albums and t.albums[0] else "") or ""
        cover = ""
        if t.cover_uri:
            cover = "https://" + t.cover_uri.replace("%%", "400x400")
        results.append({
            "id": str(t.id),
            "title": t.title or "",
            "artist": artists,
            "album": album,
            "duration": duration,
            "thumbnail": cover,
            "url": "yandex:" + str(t.id),
            "source": "Яндекс Музыка",
        })
    return results, ""


def _resolve_bandcamp(url):
    """Доразрешает страницу трека Bandcamp до полной метадаты через yt-dlp."""
    try:
        p = _run([
            "--dump-single-json", "--skip-download", "--no-warnings",
            "--no-playlist", url,
        ], timeout=CHECK_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None
    if p.returncode != 0:
        return None
    try:
        j = json.loads(p.stdout)
    except ValueError:
        return None
    page_url = j.get("webpage_url") or j.get("url") or url
    duration = int(j.get("duration") or 0)
    if duration and duration > MAX_DURATION:
        return None
    return {
        "id": str(j.get("id") or page_url),
        "title": j.get("track") or j.get("title") or "",
        "artist": (j.get("artist") or j.get("uploader") or ""),
        "album": j.get("album") or "",
        "duration": duration,
        "thumbnail": j.get("thumbnail") or "",
        "url": page_url,
        "source": "Bandcamp",
    }


def _search_bandcamp(query, limit):
    """Ищет одиночные треки на Bandcamp (DuckDuckGo по сайту).

    Каждый найденный url доразрешается до полной метадаты через yt-dlp
    (это же гарантирует играбельность). Возвращает (results, err)."""
    artist, title = split_artist_title(query, "")
    if not artist or not title:
        return [], ""
    try:
        from selections.providers import bandcamp as bc
        urls = bc.search_track(artist, title, limit=limit * 2)
    except Exception:
        return [], ""
    if not urls:
        return [], ""
    results = []
    with ThreadPoolExecutor(max_workers=min(6, len(urls))) as ex:
        for j in ex.map(_resolve_bandcamp, urls):
            if j:
                results.append(j)
            if len(results) >= limit:
                break
    return results, ""


def _search_archiveorg(query, limit):
    """Ищет аудиофайлы на archive.org через advancedsearch API.

    Возвращает (results, err). Файлы прямые и статичные (в формате
    yt-dlp-читабельного URL), поэтому отдельная проверка играбельности
    не нужна."""
    artist, title = split_artist_title(query, "")
    if not artist or not title:
        return [], ""
    try:
        from selections.providers import archiveorg as ao
        entries = ao.search_track(artist, title, limit=limit * 2)
    except Exception:
        return [], ""
    results = []
    seen = set()
    for e in entries:
        url = e.get("url") or ""
        if url in seen:
            continue
        seen.add(url)
        duration = int(e.get("duration") or 0)
        if duration and duration > MAX_DURATION:
            continue
        name = e.get("title") or ""
        # Имя файла должно содержать название или исполнителя целым словом
        # (иначе «CreepOk»/«Creeps» пройдут по подстроке).
        if not (re.search(r"\b" + re.escape(title) + r"\b", name, flags=re.I)
                or re.search(r"\b" + re.escape(artist) + r"\b", name, flags=re.I)):
            continue
        title_clean = re.sub(r"\.(mp3|ogg|m4a|opus|flac)$", "", name, flags=re.I)
        results.append({
            "id": e.get("url") or "",
            "title": title_clean or name,
            "artist": artist,
            "album": "",
            "duration": duration,
            "thumbnail": "",
            "url": e.get("url") or "",
            "source": "Archive.org",
        })
        if len(results) >= limit:
            break
    return results, ""


def search_album(query, limit=8, timeout=30):
    """Ищет альбомы через innerTube API YouTube Music.

    Обычный поиск не отдаёт альбомы как плейлисты, поэтому ходим напрямую
    в youtubei/v1/search: полка «Albums» содержит предметы с
    watchPlaylistEndpoint.playlistId (OLAK…) — id альбомного плейлиста,
    который уже умеет вытаскивать yt-dlp (--flat-playlist).
    Возвращает список {title, subtitle, olak}."""
    payload = json.dumps({
        "context": {"client": _YT_REMIX_CLIENT},
        "query": query or "",
        "params": "",
    }).encode("utf-8")
    url = (_YT_REMIX_BASE + "search?key=" + _YT_REMIX_KEY + "&prettyPrint=false")
    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "Mozilla/5.0")
    req.add_header("Origin", "https://music.youtube.com")
    req.add_header("Referer", "https://music.youtube.com/")
    try:
        proxy = _get_proxy() if _needs_proxy([url]) else ""
        if proxy:
            handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            opener = urllib.request.build_opener(handler)
        else:
            opener = urllib.request.build_opener()
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []

    albums = []
    seen = set()

    def flex_texts(lr):
        out = []
        for fc in (lr.get("flexColumns") or []):
            col = fc.get("musicResponsiveListItemFlexColumnRenderer") or {}
            runs = (col.get("text") or {}).get("runs") or []
            out.append("".join(r.get("text", "") for r in runs))
        return out

    def find_olak(node, found):
        if isinstance(node, dict):
            wpe = node.get("watchPlaylistEndpoint") or {}
            pid = str(wpe.get("playlistId") or "")
            if pid.startswith(OLAK_PREFIX):
                found.add(pid)
            for v in node.values():
                find_olak(v, found)
        elif isinstance(node, list):
            for v in node:
                find_olak(v, found)

    def walk(node):
        if isinstance(node, dict):
            if "musicResponsiveListItemRenderer" in node:
                lr = node["musicResponsiveListItemRenderer"]
                found = set()
                find_olak(lr, found)
                if found:
                    texts = flex_texts(lr)
                    title = texts[0] if texts else ""
                    sub = texts[1] if len(texts) > 1 else ""
                    for olak in found:
                        if title and olak not in seen:
                            seen.add(olak)
                            albums.append({"title": title, "subtitle": sub, "olak": olak})
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return albums[:limit]


def playlist_tracks(url, timeout=90):
    """Возвращает треки плейлиста/альбома по URL через yt-dlp flat-playlist.

    Подходит для любых плейлистов (YouTube Music OLAK, Bandcamp-альбом и т.п.).
    Каждый трек: {id, title, artist, duration, url}."""
    try:
        p = _run([
            "--dump-json", "--no-playlist", "--skip-download", "--no-warnings",
            "--flat-playlist", url,
        ], timeout=timeout)
    except subprocess.TimeoutExpired:
        return []
    if p.returncode != 0:
        return []
    tracks = []
    for line in p.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            j = json.loads(line)
        except ValueError:
            continue
        vid = j.get("id") or ""
        title = j.get("title") or ""
        if not vid or not title:
            continue
        duration = int(j.get("duration") or 0)
        if duration and duration > MAX_DURATION:
            continue
        url2 = j.get("url") or j.get("webpage_url") or ""
        tracks.append({
            "id": vid,
            "title": title,
            "artist": (j.get("artist") or j.get("uploader") or ""),
            "duration": duration,
            "url": url2,
        })
    return tracks


def search_album_playlist(olak, timeout=90):
    """Возвращает треки альбома по OLAK-id через yt-dlp flat-playlist.

    Каждый трек: {id, title, artist, duration, url}."""
    url = "https://music.youtube.com/playlist?list=" + olak
    return playlist_tracks(url, timeout=timeout)


def _norm_ws(s):
    return re.sub(r"[\W_]+", "", (s or "").casefold())


def _relevance(query, title, artist):
    """Оценка соответствия результата запросу (0..~7)."""
    q = (query or "").casefold().strip()
    hay = f"{artist or ''} {title or ''}".casefold()
    h_tokens = set(re.findall(r"[a-zа-яё0-9]+", hay))
    tokens = [t for t in re.findall(r"[a-zа-яё0-9]+", q) if len(t) >= 2]
    if not tokens:
        return 0.0
    score = 0.0
    if hay.strip() == q:
        score += 3.0
    if q in hay:
        score += 1.8
    hit = sum(1 for t in tokens if t in h_tokens)
    score += (hit / len(tokens)) * 2.0
    if (title or "").casefold().strip() == q:
        score += 1.5
    if (artist or "").casefold().strip() == q:
        score += 1.0
    return score


# Порядок источников для тайбрейка при равной релевантности.
_SRC_ORDER = {
    "Яндекс Музыка": -1, "YouTube Music": 0, "SoundCloud": 1,
    "YouTube": 2, "Bandcamp": 3, "Archive.org": 4,
}

# Маркеры не-оригиналов (лайв/ремикс/кавер/инструментал и т.п.).
# Если маркер встречается в самом запросе — фильтр по нему не применяется
# (например, пользователь явно ищет «Nirvana MTV Unplugged»).
_NON_ORIGINAL_MARKERS = (
    "live", "live at", "live from", "live in", "live session",
    "unplugged", "mtv unplugged", "bootleg", "acoustic",
    "acoustic version", "karaoke", "remix", "remixes", "remixed",
    "instrumental", "instrumentals", "instrumental version",
    "backing track", "backing tracks",
    "cover", "covers", "cover version", "tribute", "demo", "demos",
    "reprise", "rehearsal", "rework", "reinterpretation",
    "acapella", "a cappella", "radio edit", "club mix", "extended mix",
    "dub mix", "slowed", "sped up", "speed up", "nightcore",
    "bass boost", "orchestral version", "piano version", "strings version",
    "re-edit", "reedit", "mashup", "mash up", "megamix", "remake",
    "lyrics", "lyric video", "reaction", "podcast", "first time hearing",
    # русские маркеры
    "лайв", "вживую", "концертная запись", "концертная версия",
    "кавер", "кавер-версия", "ремикс", "ремикс-версия",
    "инструментал", "инструментальная версия", "караоке",
    "акустическая версия", "акустика", "трибьют", "акапелла", "минус",
)

# Паттерны бутлегов/концертных записей: даты (1995-05-02), «1985-07-13» и т.п.
_NON_ORIGINAL_PATTERNS = (
    re.compile(r"\b(?:19|20)\d{2}[-/.](?:0?[1-9]|1[0-2])[-/.](?:0?[1-9]|[12]\d|3[01])\b"),
    re.compile(r"\blive[- ](?:session|recording|version|at|from|in|on)\b"),
    re.compile(r"\b(?:concert|live bootleg|soundboard|audience recording)\b"),
)


def _artist_mismatch(query_artist, result_artist):
    """Чужой исполнитель? Сравниваем только в одном письме (кириллица/латиница).

    Используем нечёткое сравнение (≥0.6) — чтобы «30 Seconds to Mars» не
    считался несовпадением с «Thirty Seconds to Mars»."""
    q_n, a_n = _norm_ws(query_artist), _norm_ws(result_artist)
    if not q_n or not a_n:
        return False
    if _script(query_artist) != _script(result_artist):
        return False
    return difflib.SequenceMatcher(None, q_n, a_n).ratio() < 0.6


def _infer_artist(results, query):
    """Угадывает исполнителя по самим результатам, когда в запросе нет
    «Исполнитель - Название» (например, «Molchat Doma Sudno»).

    Если первые 1-2 слова запроса встречаются как исполнитель хотя бы у
    одного результата — они и есть артист. Для чистых названий («Let It Be»)
    совпадения не будет, и фильтр по исполнителю не применяется."""
    words = re.findall(r"[a-zа-яё0-9]+", (query or "").casefold())
    for n in (1, 2):
        if len(words) < n:
            continue
        cand = " ".join(words[:n])
        for r in results:
            if not _artist_mismatch(cand, r.get("artist") or ""):
                return cand
    return ""


def _filter_non_original(results, query):
    """Оставляет только «оригинальные» треки.

    Отсекает лайв/ремиксы/каверы/инструменталки, записи с датами (бутлеги)
    и результаты, где исполнитель явно не совпадает с запрошенным."""
    q = (query or "").casefold()
    q_artist, _ = split_artist_title(query, "")
    if not q_artist:
        q_artist = _infer_artist(results, query)
    kept = []
    for r in results:
        hay = f"{r.get('artist') or ''} {r.get('title') or ''}".casefold()
        bad = False
        for mk in _NON_ORIGINAL_MARKERS:
            if mk in q:
                continue
            if re.search(r"\b" + re.escape(mk) + r"\b", hay):
                bad = True
                break
        if not bad:
            for pat in _NON_ORIGINAL_PATTERNS:
                m = pat.search(hay)
                if m and m.group(0).casefold() not in q:
                    bad = True
                    break
        # Кавер в стиле «Чужой ИСПОЛНИТЕЛЬ - Название оригинала»: имя искомого
        # артиста встречается в заголовке, но сам исполнитель другой.
        if not bad and q_artist and _artist_mismatch(q_artist, r.get("artist") or ""):
            bad = True
        if not bad:
            kept.append(r)
    return kept

_CYRILLIC_RE = re.compile(r"[а-яё]")
_LATIN_RE = re.compile(r"[a-z]")

# Мягкий штраф за несовпадение письма запроса и результата.
LANG_PENALTY = 1.0


def _script(text):
    """Определяет письмо строки: 'ru' (кириллица), 'en' (латиница) или ''."""
    text = (text or "").casefold()
    if _CYRILLIC_RE.search(text):
        return "ru"
    if _LATIN_RE.search(text):
        return "en"
    return ""


def _ranked_score(query, r, album=""):
    """Релевантность результата с учётом языкового приоритета.

    Если запрос написан на кириллице/латинице, а результат — на другом
    письме, из оценки вычитается мягкий штраф (результат не отбрасывается,
    просто опускается ниже). Если известен целевой альбом — результаты
    с совпадающим полем album получают заметный бонус (официальная версия)."""
    score = _relevance(query, r["title"], r["artist"])
    q_lang = _script(query)
    if q_lang:
        res_lang = _script(f"{r['artist']} {r['title']}")
        if res_lang and res_lang != q_lang:
            score -= LANG_PENALTY
    if album:
        want = _norm_ws(album)
        res_album = _norm_ws(r.get("album") or "")
        if want and res_album:
            if res_album == want:
                score += 2.0
            elif res_album[: max(8, len(want) // 2)] == want[: max(8, len(want) // 2)]:
                score += 1.2
    return score


def iter_search(query, limit=SEARCH_LIMIT):
    """Генератор: ищет по всем источникам параллельно и отдаёт
    (source_name, results) по мере готовности каждого источника.

    Результаты уже пропущены через _filter_non_original. Источники, не
    успевшие до SEARCH_DEADLINE, пропускаются. Удобен для потоковой выдачи
    (SSE): первые источники приходят за 1-5 секунд, YouTube Music — позже."""
    query = (query or "").strip()
    if not query:
        raise ValueError("Пустой запрос")

    def run_provider(name, prefix, kind):
        if kind == "yandex":
            return _search_yandex(query, limit)
        if kind == "bandcamp":
            return _search_bandcamp(query, limit)
        if kind == "archiveorg":
            return _search_archiveorg(query, limit)
        if kind == "flat":
            results, err = _search_flat(prefix.format(limit=limit) + query, name)
            if err:
                return [], err
            playable, _ = _filter_playable(results)
            return playable, ""
        return _search_ytm(query, limit)

    ex = ThreadPoolExecutor(max_workers=len(PROVIDERS))
    try:
        futures = {
            ex.submit(run_provider, name, prefix, kind): name
            for name, prefix, kind in PROVIDERS
        }
        deadline = time.monotonic() + SEARCH_DEADLINE
        pending = set(futures)
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                for f in as_completed(pending, timeout=remaining):
                    pending.discard(f)
                    name = futures[f]
                    try:
                        results, err = f.result()
                    except Exception as exc:
                        err = str(exc)
                        results = []
                    if err or not results:
                        continue
                    filtered = _filter_non_original(results, query)
                    if filtered:
                        yield name, filtered
                break
            except TimeoutError:
                break
    finally:
        ex.shutdown(wait=False)


def search(query, limit=SEARCH_LIMIT, album=""):
    """Ищет треки сразу по всем источникам и ранжирует по релевантности.

    Оборачивает iter_search: ждёт источники (с ранним выходом при достатке
    кандидатов), сливает результаты, одинаковые (название+исполнитель)
    сворачивает в один и возвращает до `limit` наиболее подходящих.
    album — необязательный контекст (название альбома) для приоритизации
    официальных версий. Возвращает {"source", "results"}."""
    results_by_source = {}
    for name, results in iter_search(query, limit):
        results_by_source[name] = results
        total = sum(len(v) for v in results_by_source.values())
        if total >= limit and len(results_by_source) >= min(2, len(PROVIDERS)):
            break

    merged = [
        (r, _ranked_score(query, r, album))
        for results in results_by_source.values()
        for r in results
    ]
    best_by_key = {}
    for r, score in merged:
        key = (_norm_ws(r["title"]), _norm_ws(r["artist"]))
        prev = best_by_key.get(key)
        if prev is None or (score, -_SRC_ORDER[r["source"]]) > (prev[1], -_SRC_ORDER[prev[0]["source"]]):
            best_by_key[key] = (r, score)

    ordered = sorted(
        best_by_key.values(),
        key=lambda x: (-x[1], _SRC_ORDER[x[0]["source"]]),
    )
    results = [r for r, _score in ordered[:limit]]
    if not results:
        return {"source": "", "results": []}
    source_label = " · ".join(dict.fromkeys(r["source"] for r in results))
    return {"source": source_label, "results": results}


def _yandex_direct(track_id, timeout=45):
    """Возвращает прямую аудиоссылку для трека Яндекс Музыки."""
    client = _yandex_client()
    if client is None:
        raise RuntimeError("Яндекс Музыка: не настроен токен")
    try:
        track = client.tracks([str(track_id)])[0]
    except Exception as exc:
        raise RuntimeError(f"Яндекс Музыка: {exc}")
    infos = track.get_download_info(get_direct_links=True)
    direct = next((i.direct_link for i in infos if i and i.direct_link), "")
    if not direct:
        raise RuntimeError("Яндекс Музыка: нет доступных форматов")
    return direct


def get_direct(url, timeout=45):
    """Возвращает прямую ссылку на аудио для прослушивания."""
    if url.startswith("yandex:"):
        track_id = url.split(":", 1)[1]
        try:
            direct = _yandex_direct(track_id, timeout=timeout)
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Яндекс Музыка: {exc}")
        return direct
    now = time.monotonic()
    hit = PLAYABLE_CACHE.get(url)
    if hit and hit.get("direct") and now - hit["ts"] < CACHE_TTL_DIRECT:
        return hit["direct"]
    args = ["--no-playlist", "--no-warnings", "--get-url", "-f", "bestaudio/best"]
    ffmpeg_dir = find_ffmpeg_dir()
    if ffmpeg_dir:
        args += ["--ffmpeg-location", ffmpeg_dir]
    p = _run([*args, url], timeout=timeout)
    if p.returncode != 0 or not p.stdout.strip():
        tail = [l for l in (p.stderr or p.stdout or "").splitlines() if l.strip()]
        raise RuntimeError(tail[-1] if tail else "Не удалось получить аудио")
    direct = p.stdout.strip().splitlines()[-1].strip()
    PLAYABLE_CACHE[url] = {"ts": now, "playable": True, "direct": direct}
    return direct


def _sanitize(name):
    name = re.sub(r"\s+", " ", name or "").strip().rstrip(".")
    name = INVALID_CHARS.sub("_", name)
    return name[:80] or "Track"


def _unique_target(root, stem):
    target = os.path.join(root, stem)
    n = 2
    while glob.glob(target + ".*"):
        target = os.path.join(root, f"{stem} ({n})")
        n += 1
    return target


def _download_yandex(track_id, root, artist_tag, title_tag, thumbnail,
                     timeout=300, progress=None, cancel=None, target=None):
    """Скачивает трек Яндекс Музыки как MP3 (прямая ссылка → файл).

    Возвращает {"filename", "path"} в том же формате, что и download().
    Прогресс по байтам из Content-Length; cancel — {"stop": bool}."""
    client = _yandex_client()
    if client is None:
        raise RuntimeError("Яндекс Музыка: не настроен токен")
    if progress:
        progress("starting", 0)

    try:
        track = client.tracks([str(track_id)])[0]
    except Exception as exc:
        raise RuntimeError(f"Яндекс Музыка: {exc}")
    infos = track.get_download_info(get_direct_links=True)
    direct = next((i.direct_link for i in infos if i and i.direct_link), "")
    if not direct:
        raise RuntimeError("Яндекс Музыка: нет доступных форматов")

    if target is None:
        stem = f"{_sanitize(artist_tag)} - {_sanitize(title_tag)}"
        target = _unique_target(root, stem)
    tmp = target + ".part"
    try:
        req = urllib.request.Request(direct, headers={"User-Agent": "Mozilla/5.0"})
        start = time.monotonic()
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            with open(tmp, "wb") as out:
                while True:
                    if cancel and cancel.get("stop"):
                        raise RuntimeError("Скачивание отменено")
                    if timeout and time.monotonic() - start > timeout:
                        raise RuntimeError("Таймаут скачивания")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    if progress and total:
                        progress("download", round(out.tell() * 100 / total))
        final = target + ".mp3"
        os.replace(tmp, final)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    if progress:
        progress("postprocess", 100)

    if artist_tag or title_tag:
        err = tags.write_metadata(final, title=title_tag or None, artist=artist_tag or None)
        if err:
            raise RuntimeError(f"Не удалось записать теги: {err}")
    cover_url = thumbnail or ""
    if cover_url:
        try:
            data = metainfo.download_image(cover_url)
            tags.write_cover(final, data)
        except Exception:
            pass
    tags.clear_cache()

    rel = os.path.relpath(final, root).replace(os.sep, "/")
    if progress:
        progress("done", 100)
    return {"filename": os.path.basename(final), "path": rel}


def download(url, root, artist="", title="", thumbnail="", timeout=300,
             progress=None, cancel=None):
    """Скачивает полный трек в root как «Исполнитель - Название».

    Приоритет — MP3 через ffmpeg; если ffmpeg недоступен или конвертация
    не удалась — m4a (bestaudio[ext=m4a]). Возвращает {"filename", "path"}.
    progress(stage, value) вызывается по ходу загрузки; cancel — словарь
    {"stop": bool} — при True процесс убивается и поднимается RuntimeError.
    """
    artist_tag, title_tag = split_artist_title(title, artist)
    stem = f"{_sanitize(artist_tag)} - {_sanitize(title_tag)}"
    target = _unique_target(root, stem)

    if url.startswith("yandex:"):
        track_id = url.split(":", 1)[1]
        return _download_yandex(
            track_id, root, artist_tag, title_tag, thumbnail,
            timeout=timeout, progress=progress, cancel=cancel,
            target=target)

    ffmpeg_dir = find_ffmpeg_dir()
    out_tmpl = target + ".%(ext)s"
    args = ["--newline", "--no-playlist", "--no-warnings", "-o", out_tmpl]
    if ffmpeg_dir:
        args += ["--ffmpeg-location", ffmpeg_dir, "-x", "--audio-format", "mp3", "--audio-quality", "0"]

    log_path = os.path.join(
        tempfile.gettempdir(), f"ytdlp_{os.getpid()}_{int(time.time() * 1000)}.log"
    )
    if progress:
        progress("starting", 0)
    rc = _run_stream([*args, url], log_path, timeout,
                     on_progress=progress, cancel=cancel)
    produced = glob.glob(target + ".*")
    if rc != 0 or not produced:
        tail = _tail_log(log_path)
        last = tail[-1] if tail else "Ошибка скачивания"
        if not ffmpeg_dir:
            raise RuntimeError(last)
        # fallback: без конвертации (m4a/webm opus)
        rc2 = _run_stream(
            ["--newline", "--no-playlist", "--no-warnings",
             "-f", "bestaudio[ext=m4a]/bestaudio[ext=webm]/best", "-o", out_tmpl, url],
            log_path, timeout, on_progress=progress, cancel=cancel,
        )
        produced = glob.glob(target + ".*")
        if rc2 != 0 or not produced:
            raise RuntimeError(last)
    elif ffmpeg_dir:
        # mp3 успешно создан
        pass

    final = produced[0]
    if artist_tag or title_tag:
        err = tags.write_metadata(final, title=title_tag or None, artist=artist_tag or None)
        if err:
            raise RuntimeError(f"Не удалось записать теги: {err}")
    if thumbnail:
        cover_url = thumbnail
    elif artist_tag or title_tag:
        try:
            cands = metainfo.itunes_search(
                f"{artist_tag} {title_tag}".strip() or "music", limit=5
            )
            cover_url = next((c["artwork_url"] for c in cands if c["artwork_url"]), "")
        except Exception:
            cover_url = ""
    else:
        cover_url = ""
    if cover_url:
        try:
            data = metainfo.download_image(cover_url)
            tags.write_cover(final, data)
        except Exception:
            pass
    tags.clear_cache()

    rel = os.path.relpath(final, root).replace(os.sep, "/")
    if progress:
        progress("done", 100)
    return {"filename": os.path.basename(final), "path": rel}


_prewarm_proxy()
