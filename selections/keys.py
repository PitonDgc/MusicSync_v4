"""Стабильные ключи (fingerprint) для треков, исполнителей и альбомов."""
import re


def norm(s):
    return re.sub(r"[\W_]+", "", (s or "").casefold())


def artist_key(name):
    return norm(name)


def track_key(artist, title):
    return f"{norm(artist)}|||{norm(title)}"


def album_key(artist, title):
    return f"{norm(artist)}|||{norm(title)}"


def similarity(a, b):
    import difflib
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()
