"""MetadataProvider: биографии, страна, жанры через Wikipedia (RU, резерв EN)."""
import re
import urllib.parse

from .. import keys
from . import http

_API = "https://{lang}.wikipedia.org/w/api.php"
_SUMMARY = "https://{lang}.wikipedia.org/api/rest_v1/page/summary/{page}"


def _find_page(name, lang, extra):
    params = {
        "action": "query", "list": "search",
        "srsearch": f"{name} {extra}", "format": "json", "utf8": 1, "srlimit": 5,
    }
    data = http.fetch_json(_API.format(lang=lang) + "?" + urllib.parse.urlencode(params))
    hits = data.get("query", {}).get("search", []) or []
    best = None
    best_score = -1
    for h in hits:
        t = h.get("title", "")
        score = keys.similarity(name, t)
        if score > best_score:
            best, best_score = t, score
    if best_score >= 0.55:
        return best
    return None


def _summary(lang, page):
    try:
        url = _SUMMARY.format(lang=lang, page=urllib.parse.quote(page.replace(" ", "_")))
        data = http.fetch_json(url, timeout=15, ua=http.BROWSER_UA)
        desc = (data.get("extract") or "").strip()
        img = (data.get("thumbnail") or {}).get("source") or \
              (data.get("originalimage") or {}).get("source") or ""
        return {"description": desc or None, "image_url": img or None}
    except Exception:
        return {"description": None, "image_url": None}


def _infobox(lang, page):
    params = {
        "action": "query", "prop": "revisions", "rvprop": "content",
        "rvslots": "main", "titles": page, "format": "json", "utf8": 1,
        "redirects": 1, "rvsection": 0,
    }
    try:
        data = http.fetch_json(_API.format(lang=lang) + "?" + urllib.parse.urlencode(params), timeout=15)
        for p in data.get("query", {}).get("pages", {}).values():
            revs = p.get("revisions") or [{}]
            slot = (revs[0].get("slots") or {}).get("main", {}) or {}
            text = slot.get("*") or slot.get("content") or revs[0].get("*") or ""
            return _parse_infobox(text)
    except Exception:
        pass
    return {}


def _clean(val):
    val = re.sub(r"<!--.*?-->", "", val, flags=re.S)
    val = re.sub(r"<[^>]+>", "", val)
    val = val.replace("'''", "").replace("''", "")
    val = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", val)
    val = re.sub(r"\{\{[^}]*\}\}", "", val)
    val = re.sub(r"<ref[^>]*/>", "", val)
    return val.strip()


def _field(text, *names):
    for n in names:
        m = re.search(r"\|\s*" + re.escape(n) + r"\s*=\s*(.*?)(?=\n\s*\|)", text, re.S)
        if m:
            return _clean(m.group(1))
    return ""


_US_STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
    "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
    "maine", "maryland", "massachusetts", "michigan", "minnesota",
    "mississippi", "missouri", "montana", "nebraska", "nevada",
    "new hampshire", "new jersey", "new mexico", "new york",
    "north carolina", "north dakota", "ohio", "oklahoma", "oregon",
    "pennsylvania", "rhode island", "south carolina", "south dakota",
    "tennessee", "texas", "utah", "vermont", "virginia", "washington",
    "west virginia", "wisconsin", "wyoming", "district of columbia",
}

_CA_PROVINCES = {
    "alberta", "british columbia", "manitoba", "new brunswick",
    "newfoundland and labrador", "nova scotia", "ontario",
    "prince edward island", "quebec", "saskatchewan",
}

_AU_STATES = {
    "new south wales", "queensland", "south australia", "tasmania",
    "victoria", "western australia",
}

_COUNTRY_ALIASES = {
    "us": "США", "usa": "США", "u.s.": "США", "u.s.a.": "США",
    "united states": "США", "united states of america": "США", "america": "США",
    "сша": "США", "соединённые штаты": "США", "соединенные штаты": "США",
    "uk": "Великобритания", "u.k.": "Великобритания",
    "england": "Великобритания", "scotland": "Великобритания",
    "wales": "Великобритания", "northern ireland": "Великобритания",
    "united kingdom": "Великобритания", "great britain": "Великобритания",
    "великобритания": "Великобритания",
    "russia": "Россия", "россия": "Россия", "рф": "Россия",
    "франция": "Франция", "france": "Франция",
    "германия": "Германия", "germany": "Германия",
    "испания": "Испания", "spain": "Испания",
    "италия": "Италия", "italy": "Италия",
    "канада": "Канада", "canada": "Канада",
    "австралия": "Австралия", "australia": "Австралия",
    "украина": "Украина", "ukraine": "Украина",
    "беларусь": "Беларусь", "belarus": "Беларусь",
    "казахстан": "Казахстан", "kazakhstan": "Казахстан",
    "япония": "Япония", "japan": "Япония",
    "швеция": "Швеция", "sweden": "Швеция",
    "нидерланды": "Нидерланды", "netherlands": "Нидерланды",
}


def _country_from_place(place):
    """Вытаскивает страну из места (origin/birth_place): последний
    сегмент через запятую, с нормализацией сокращений."""
    text = _clean(place)
    parts = [p.strip() for p in re.split(r"[,;\u2013\-()]+", text) if p.strip()]
    parts = [p for p in parts if "|" not in p and "}" not in p]
    if not parts:
        return ""
    for part in reversed(parts):
        key = part.strip(".").casefold()
        if key in _COUNTRY_ALIASES:
            return _COUNTRY_ALIASES[key]
        if key in _US_STATES:
            return "США"
        if key in _CA_PROVINCES:
            return "Канада"
        if key in _AU_STATES:
            return "Австралия"
    return parts[-1]


def _parse_infobox(text):
    genres = _field(text, "жанры", "жанр", "genres", "genre")
    country = _field(text, "страна", "country", "происхождение",
                     "birth_place", "место рождения", "origin")
    years = _field(text, "годы активн", "годы", "years_active")
    members = _field(text, "участники", "состав", "current_members")
    out = {}
    if genres:
        parts = [p.strip() for p in re.split(r"[,;·]+", genres) if p.strip()]
        out["genres"] = parts[:5]
    if country:
        out["country"] = _country_from_place(country)
    if years:
        out["years_active"] = _clean(years)
    return out


_bio_cache = {}


def get_artist_bio(name):
    """Возвращает {description, country, genres, image_url, years_active}
    или None, если ничего не найдено. Результат кэшируется по имени."""
    if not name:
        return None
    key = (name or "").strip().casefold()
    if key in _bio_cache:
        return _bio_cache[key]
    bio = {}
    for lang, extra in (("ru", "музыкант"), ("en", "musician")):
        try:
            page = _find_page(name, lang, extra)
        except Exception:
            page = None
        if not page:
            continue
        info = _infobox(lang, page)
        summ = _summary(lang, page)
        for k, v in info.items():
            if v:
                bio.setdefault(k, v)
        for k, v in summ.items():
            if v:
                bio.setdefault(k, v)
        if bio.get("description") and bio.get("genres") and bio.get("country"):
            break
    _bio_cache[key] = bio if bio else None
    return _bio_cache[key]


def artist_description(name):
    """Короткое описание 2-5 предложений для карточки исполнителя."""
    bio = get_artist_bio(name)
    if not bio:
        return ""
    desc = bio.get("description") or ""
    sentences = re.split(r"(?<=[.!?])\s+", desc)
    desc = " ".join(sentences[:5])
    return desc
