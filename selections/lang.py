"""Фильтр кандидатов по языку: только русский и английский.

Язык определяется по коду страны из ISRC (код страны регистрации записи).
Правило:
- коды русскоязычного ареала (СНГ + Прибалтика) и англоговорящих стран — разрешены;
- стандартные коды ISO 3166-1, не входящие в эти списки — отсеиваются
  (французский/немецкий/испанский и прочий не RU/EN репертуар);
- отсутствующий ISRC и псевдокоды мейджор-лейблов (QZ, QM, CB и т.п.) —
  «неизвестные», допускаются, чтобы не терять международный англоязычный
  репертуар (Brent Faiyaz, SZA и другие регистрируются именно с ними).

ISRC берётся из ответов Deezer: альбомы/поиск содержат его напрямую,
для чартов и топ-треков исполнителей дозагружается по /track/{id}.
Результаты кэшируются в памяти процесса.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

from .providers import deezer

_RU_ISRC = {
    "RU", "UA", "BY", "KZ", "AM", "AZ", "GE",
    "MD", "KG", "UZ", "TJ", "TM",
    "LT", "LV", "EE",
}

_EN_ISRC = {
    "US", "GB", "CA", "AU", "NZ", "IE", "ZA",
    "JM", "TT", "BS", "BB", "GY", "BZ",
    "GH", "NG", "KE", "UG", "TZ", "ZM", "ZW", "BW", "NA", "MW",
    "PH", "PK", "LK", "SG", "MT", "CY",
    "TC", "AI", "AG", "DM", "GD", "KN", "LC", "VC",
    "KY", "BM", "GI", "JE", "GG", "IM", "MS", "VG",
}

# ISO 3166-1 alpha-2 (все стандартные коды). Коды, которых тут нет,
# считаются псевдокодами мейджор-лейблов и не отсеиваются.
_ISO = frozenset({
    "AD", "AE", "AF", "AG", "AI", "AL", "AM", "AO", "AQ", "AR", "AS", "AT",
    "AU", "AW", "AX", "AZ",
    "BA", "BB", "BD", "BE", "BF", "BG", "BH", "BI", "BJ", "BL", "BM", "BN",
    "BO", "BQ", "BR", "BS", "BT", "BV", "BW", "BY", "BZ",
    "CA", "CC", "CD", "CF", "CG", "CH", "CI", "CK", "CL", "CM", "CN", "CO",
    "CR", "CU", "CV", "CW", "CX", "CY", "CZ",
    "DE", "DJ", "DK", "DM", "DO", "DZ",
    "EC", "EE", "EG", "EH", "ER", "ES", "ET",
    "FI", "FJ", "FK", "FM", "FO", "FR",
    "GA", "GB", "GD", "GE", "GF", "GG", "GH", "GI", "GL", "GM", "GN", "GP",
    "GQ", "GR", "GS", "GT", "GU", "GW", "GY",
    "HK", "HM", "HN", "HR", "HT", "HU",
    "ID", "IE", "IL", "IM", "IN", "IO", "IQ", "IR", "IS", "IT",
    "JE", "JM", "JO", "JP",
    "KE", "KG", "KH", "KI", "KM", "KN", "KP", "KR", "KW", "KY", "KZ",
    "LA", "LB", "LC", "LI", "LK", "LR", "LS", "LT", "LU", "LV", "LY",
    "MA", "MC", "MD", "ME", "MF", "MG", "MH", "MK", "ML", "MM", "MN", "MO",
    "MP", "MQ", "MR", "MS", "MT", "MU", "MV", "MW", "MX", "MY", "MZ",
    "NA", "NC", "NE", "NF", "NG", "NI", "NL", "NO", "NP", "NR", "NU", "NZ",
    "OM",
    "PA", "PE", "PF", "PG", "PH", "PK", "PL", "PM", "PN", "PR", "PS", "PT",
    "PW", "PY",
    "QA",
    "RE", "RO", "RS", "RU", "RW",
    "SA", "SB", "SC", "SD", "SE", "SG", "SH", "SI", "SJ", "SK", "SL", "SM",
    "SN", "SO", "SR", "SS", "ST", "SV", "SX", "SY", "SZ",
    "TC", "TD", "TF", "TG", "TH", "TJ", "TK", "TL", "TM", "TN", "TO", "TR",
    "TT", "TV", "TW", "TZ",
    "UA", "UG", "UM", "US", "UY", "UZ",
    "VA", "VC", "VE", "VG", "VI", "VN", "VU",
    "WF", "WS",
    "YE", "YT",
    "ZA", "ZM", "ZW",
})

_ISRC_CACHE = {}
_ISRC_LOCK = threading.Lock()


def isrc_allowed(isrc):
    """True, если код ISRC соответствует русско/англоязычной стране
    или не поддаётся определению (пустой/псевдокод мейджор-лейбла)."""
    cc = (isrc or "")[:2].upper()
    if not cc:
        return True
    if cc in _RU_ISRC or cc in _EN_ISRC:
        return True
    if cc not in _ISO:
        return True
    return False


def _fetch_isrc(deezer_id):
    try:
        data = deezer.get_track(deezer_id) or {}
        return (data.get("isrc") or "").strip()
    except Exception:
        return ""


def enrich_tracks(tracks):
    """Заполняет track.isrc для треков с deezer_id, у которых он пустой.

    Запросы выполняются параллельно; результаты кэшируются."""
    tracks = list(tracks or [])
    need = []
    with _ISRC_LOCK:
        for t in tracks:
            did = getattr(t, "deezer_id", None)
            if not did or not hasattr(t, "isrc"):
                continue
            if t.isrc:
                continue
            if did in _ISRC_CACHE:
                t.isrc = _ISRC_CACHE[did]
            else:
                need.append(t)

    def fetch(t):
        isrc = _fetch_isrc(t.deezer_id)
        t.isrc = isrc
        with _ISRC_LOCK:
            _ISRC_CACHE[t.deezer_id] = isrc
        return t

    if need:
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(fetch, need))
    return tracks


def filter_tracks(tracks):
    """Отсеивает треки по языку. Треки без ISRC допускаются."""
    tracks = enrich_tracks(tracks)
    return [t for t in tracks if isrc_allowed(t.isrc)]
