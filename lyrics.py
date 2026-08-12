import json
import os
import re

import db

_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(text):
    """Парсит LRC-текст в список {time, text}, отсортированный по времени."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        matches = list(_TIME_RE.finditer(line))
        if not matches:
            continue
        content = _TIME_RE.sub("", line).strip()
        for m in matches:
            mm, ss = int(m.group(1)), int(m.group(2))
            frac = m.group(3)
            sec = mm * 60 + ss
            if frac:
                sec += int(frac) / (10 ** len(frac))
            out.append({"time": round(sec, 3), "text": content})
    out.sort(key=lambda x: x["time"])
    return out


def _lrc_candidates(filepath):
    base, _ = os.path.splitext(filepath)
    return [base + ".lrc", filepath + ".lrc"]


def find_lrc(filepath):
    for cand in _lrc_candidates(filepath):
        if os.path.isfile(cand):
            return cand
    return None


def _read_text_file(path):
    for enc in ("utf-8", "cp1251"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            continue
    return None


def _encode(parsed, text):
    if parsed:
        return 1, json.dumps(parsed, ensure_ascii=False)
    return 0, text


def _decode(synced, content, source):
    if synced:
        try:
            return {"synced": True, "lines": json.loads(content), "source": source}
        except ValueError:
            pass
    return {"synced": False, "text": content, "source": source}


def read_embedded_lyrics(filepath):
    """Извлекает встроенный текст из тегов (USLT/SYLT/©lyr/LYRICS)."""
    try:
        ext = os.path.splitext(filepath)[1].lower()
        if ext == ".mp3":
            from mutagen.id3 import ID3, USLT, SYLT
            id3 = ID3(filepath)
            plain = None
            for frame in id3.values():
                if isinstance(frame, USLT) and frame.text:
                    return frame.text
                if isinstance(frame, SYLT) and frame.text:
                    plain = "\n".join(frame.text)
            return plain
        elif ext in (".m4a", ".mp4"):
            from mutagen.mp4 import MP4
            audio = MP4(filepath)
            lyr = audio.get("\xa9lyr")
            if lyr:
                return lyr[0]
        elif ext in (".flac", ".ogg"):
            if ext == ".flac":
                from mutagen.flac import FLAC
                audio = FLAC(filepath)
            else:
                from mutagen.oggvorbis import OggVorbis
                audio = OggVorbis(filepath)
            if audio.tags and "lyrics" in audio.tags:
                return audio.tags["lyrics"][0]
    except Exception:
        return None
    return None


def _cache_save(user_id, rel, synced, content):
    db.execute(
        "INSERT INTO lyrics(user_id, path, synced, content, updated_at) "
        "VALUES(?,?,?,?,datetime('now')) "
        "ON CONFLICT(user_id, path) DO UPDATE SET synced=excluded.synced, "
        "content=excluded.content, updated_at=excluded.updated_at",
        (user_id, rel, synced, content),
    )


def load_lyrics(filepath, rel, user_id):
    """Возвращает текст/строки или None. Кеш БД, затем .lrc, затем встроенные теги."""
    row = db.query_one(
        "SELECT synced, content FROM lyrics WHERE user_id=? AND path=?", (user_id, rel)
    )
    if row and row["content"]:
        return _decode(row["synced"], row["content"], "database")
    lrc = find_lrc(filepath)
    if lrc:
        text = _read_text_file(lrc)
        if text is None:
            return None
        parsed = parse_lrc(text)
        synced, content = _encode(parsed, text)
        _cache_save(user_id, rel, synced, content)
        return _decode(synced, content, "lrc")
    embedded = read_embedded_lyrics(filepath)
    if embedded:
        parsed = parse_lrc(embedded)
        synced, content = _encode(parsed, embedded)
        _cache_save(user_id, rel, synced, content)
        return _decode(synced, content, "embedded")
    return None


def save_lyrics(rel, text, user_id):
    """Сохраняет текст пользователя в БД (автоопределение синхронизации)."""
    parsed = parse_lrc(text)
    synced, content = _encode(parsed, text)
    _cache_save(user_id, rel, synced, content)
    return _decode(synced, content, "database")
