"""Категории рекомендаций и логика их назначения (ТЗ 7)."""
from typing import Optional

CATEGORY_LABELS = {
    "popular": "🔥 Популярный исполнитель",
    "underrated": "💎 Недооценённый",
    "experiment": "🧪 Эксперимент",
    "similar": "🎸 Похож на ...",
    "foreign": "🌍 Из другой страны",
    "new": "🆕 Новый исполнитель",
    "rising": "📈 Набирает популярность",
    "legend": "📀 Легенда жанра",
    "random": "🎲 Случайный выбор",
}

_CIS_COUNTRIES = {
    "россия", "рф", "russia", "ссср", "cccp", "украина", "ukraine",
    "беларусь", "белоруссия", "belarus", "казахстан", "kazakhstan",
    "украина/россия", "россия/украина", "армения", "armenia",
    "азербайджан", "azerbaijan", "грузия", "georgia", "молдова", "moldova",
    "киргизия", "kyrgyzstan", "узбекистан", "uzbekistan", "таджикистан",
    "tajikistan", "туркмения", "turkmenistan", "латвия", "latvia",
    "литва", "lithuania", "эстония", "estonia", "польша", "poland",
}


def label(code: str, similar_to: Optional[str] = None) -> str:
    if code == "similar" and similar_to:
        return f"🎸 Похож на {similar_to}"
    return CATEGORY_LABELS.get(code, CATEGORY_LABELS["random"])


def assign_artist_category(
    name: str,
    similar_to: Optional[str],
    fans: Optional[int],
    country: Optional[str],
    album_year: Optional[int],
    in_chart: bool,
    current_year: int,
) -> str:
    """Определяет категорию исполнителя по эвристикам.

    Приоритет: похож на библиотеку -> легенда -> новый -> из другой страны
    -> популярный -> недооценённый -> набирающий популярность -> случайный.
    """
    if similar_to:
        return "similar"
    if fans and fans >= 2000000 and (album_year and album_year <= current_year - 8):
        return "legend"
    if album_year and album_year >= current_year - 1:
        return "new"
    if country and _is_foreign(country):
        return "foreign"
    if in_chart and fans and fans >= 500000:
        return "popular"
    if fans is not None and fans < 500000 and not in_chart:
        return "underrated"
    if fans is not None and fans >= 150000:
        return "rising"
    return "random"


def _is_foreign(country: str) -> bool:
    c = (country or "").strip().casefold()
    if not c:
        return False
    return c not in _CIS_COUNTRIES


is_foreign = _is_foreign


def track_category_from_artist(code: str) -> str:
    """Категория трека наследуется от категории исполнителя."""
    return code
