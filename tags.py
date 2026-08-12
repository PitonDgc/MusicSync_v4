import os
import re
import base64

_cache = {}
_bytes = 0
_BUDGET = 100 * 1024 * 1024
_MAX_ENTRIES = 2000


def clear_cache():
    global _bytes
    _cache.clear()
    _bytes = 0


def _stat_key(path):
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _cache_get(kind, path):
    key = _stat_key(path)
    if key is None:
        return None
    entry = _cache.get((kind, path))
    if entry and entry[0] == key:
        return entry[1]
    return None


def _cache_set(kind, path, value):
    global _bytes
    key = _stat_key(path)
    if key is None:
        return
    if len(_cache) > _MAX_ENTRIES or _bytes > _BUDGET:
        _cache.clear()
        _bytes = 0
    _cache[(kind, path)] = (key, value)
    if kind == "cover" and value and value[0]:
        try:
            _bytes += len(value[0])
        except TypeError:
            pass


def sniff_image_mime(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "image/jpeg"


def _parse_int(v):
    m = re.match(r"\d+", str(v or ""))
    return int(m.group()) if m else 0


def _parse_year(v):
    m = re.search(r"(19|20)\d{2}", str(v or ""))
    return int(m.group()) if m else 0


def _fallback_meta(filepath):
    return {
        "title": os.path.splitext(os.path.basename(filepath))[0],
        "artist": "",
        "album": "",
        "genre": "",
        "year": 0,
        "track_no": 0,
        "duration": 0,
        "bitrate": 0,
        "sample_rate": 0,
        "bits_per_sample": 0,
    }


def read_cover_art(filepath):
    """Извлекает обложку альбома из тега. Возвращает (данные, mime)."""
    cached = _cache_get("cover", filepath)
    if cached is not None:
        return cached
    data = None
    mime = None
    try:
        ext = os.path.splitext(filepath)[1].lower()
        if ext == ".mp3":
            from mutagen.id3 import ID3, APIC
            id3 = ID3(filepath)
            for frame in id3.values():
                if isinstance(frame, APIC):
                    data = frame.data
                    mime = frame.mime
                    break
        elif ext == ".flac":
            from mutagen.flac import FLAC
            audio = FLAC(filepath)
            if audio.tags and "metadata_block_picture" in audio.tags:
                raw = base64.b64decode(audio.tags["metadata_block_picture"])
                from mutagen._vorbis import VorbisImage
                vi = VorbisImage(raw)
                data = vi.data
                mime = vi.mime
        elif ext == ".m4a":
            from mutagen.mp4 import MP4
            audio = MP4(filepath)
            if audio.get("covr"):
                data = bytes(audio["covr"][0])
                mime = sniff_image_mime(data)
    except Exception:
        data = None
    if data:
        if not mime or not mime.startswith("image/"):
            mime = sniff_image_mime(data)
        result = (data, mime)
    else:
        result = (None, None)
    _cache_set("cover", filepath, result)
    return result


def _apply_common(meta, tag, filepath):
    meta["title"] = tag.get("title", [""])[0] or os.path.splitext(os.path.basename(filepath))[0]
    meta["artist"] = tag.get("artist", [""])[0] or ""
    meta["album"] = tag.get("album", [""])[0] or ""
    meta["genre"] = tag.get("genre", [""])[0] or ""
    meta["year"] = _parse_year(tag.get("date", [""])[0])
    meta["track_no"] = _parse_int(tag.get("tracknumber", [""])[0])


def read_tags(filepath):
    """Чтение ID3-тегов через mutagen."""
    cached = _cache_get("tags", filepath)
    if cached is not None:
        return cached
    meta = _fallback_meta(filepath)
    try:
        from mutagen.mp3 import MP3
        from mutagen.easyid3 import EasyID3
        from mutagen.flac import FLAC
        from mutagen.mp4 import MP4
        from mutagen.oggvorbis import OggVorbis

        audio = None
        ext = os.path.splitext(filepath)[1].lower()

        if ext == ".mp3":
            # MP3 проксирует .get() на теги EasyID3
            audio = MP3(filepath, ID3=EasyID3)
            _apply_common(meta, audio, filepath)
        elif ext == ".flac":
            audio = FLAC(filepath)
            _apply_common(meta, audio, filepath)
        elif ext == ".ogg":
            audio = OggVorbis(filepath)
            _apply_common(meta, audio, filepath)
        elif ext in (".m4a", ".mp4"):
            audio = MP4(filepath)
            meta["title"] = (audio.get("\xa9nam", [""])[0] or os.path.splitext(os.path.basename(filepath))[0])
            meta["artist"] = audio.get("\xa9ART", [""])[0] or ""
            meta["album"] = audio.get("\xa9alb", [""])[0] or ""
            meta["genre"] = audio.get("\xa9gen", [""])[0] or ""
            meta["year"] = _parse_year(audio.get("\xa9day", [""])[0])
            trkn = audio.get("trkn")
            if trkn:
                meta["track_no"] = _parse_int(trkn[0][0] if isinstance(trkn[0], tuple) else trkn[0])

        if audio is not None:
            try:
                meta["duration"] = int(audio.info.length)
            except (AttributeError, TypeError):
                pass
            try:
                info = audio.info
                meta["bitrate"] = int(getattr(info, "bitrate", 0) or 0)
                meta["sample_rate"] = int(getattr(info, "sample_rate", 0) or 0)
                meta["bits_per_sample"] = int(getattr(info, "bits_per_sample", 0) or 0)
            except (AttributeError, TypeError):
                pass

        meta["title"] = meta["title"] or os.path.splitext(os.path.basename(filepath))[0]
        _cache_set("tags", filepath, meta)
        return meta

    except Exception:
        _cache_set("tags", filepath, meta)
        return meta


# ===== WRITING TAGS / COVER =====

def write_metadata(filepath, title=None, artist=None, album=None, genre=None,
                   year=None, track_no=None):
    """Записывает переданные поля метаданных в файл.
    Возвращает None при успехе или строку с ошибкой."""
    ext = os.path.splitext(filepath)[1].lower()
    try:
        if ext == ".mp3":
            from mutagen.easyid3 import EasyID3
            from mutagen.id3 import ID3NoHeaderError
            try:
                audio = EasyID3(filepath)
            except ID3NoHeaderError:
                audio = EasyID3()
                audio.filename = filepath
            if title is not None:
                audio["title"] = title
            if artist is not None:
                audio["artist"] = artist
            if album is not None:
                audio["album"] = album
            if genre is not None:
                audio["genre"] = genre
            if year:
                audio["date"] = str(year)
            if track_no:
                audio["tracknumber"] = str(track_no)
            audio.save()
        elif ext == ".flac":
            from mutagen.flac import FLAC
            audio = FLAC(filepath)
            _set_vorbis(audio, title=title, artist=artist, album=album, genre=genre,
                        year=year, track_no=track_no)
            audio.save()
        elif ext == ".ogg":
            from mutagen.oggvorbis import OggVorbis
            audio = OggVorbis(filepath)
            _set_vorbis(audio, title=title, artist=artist, album=album, genre=genre,
                        year=year, track_no=track_no)
            audio.save()
        elif ext in (".m4a", ".mp4"):
            from mutagen.mp4 import MP4
            audio = MP4(filepath)
            if title is not None:
                audio["\xa9nam"] = [title]
            if artist is not None:
                audio["\xa9ART"] = [artist]
            if album is not None:
                audio["\xa9alb"] = [album]
            if genre is not None:
                audio["\xa9gen"] = [genre]
            if year:
                audio["\xa9day"] = [str(year)]
            if track_no:
                audio["trkn"] = [(int(track_no), 0)]
            audio.save()
        elif ext == ".wma":
            from mutagen.asf import ASF
            audio = ASF(filepath)
            if title is not None:
                audio["WM/Title"] = [title]
            if artist is not None:
                audio["WM/AlbumArtist"] = [artist]
            if album is not None:
                audio["WM/AlbumTitle"] = [album]
            if genre is not None:
                audio["WM/Genre"] = [genre]
            if year:
                audio["WM/Year"] = [str(year)]
            if track_no:
                audio["WM/TrackNumber"] = [str(int(track_no))]
            audio.save()
        else:
            return f"неподдерживаемый формат «{ext}»"
        _cache.pop(("tags", filepath), None)
        _cache.pop(("cover", filepath), None)
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def _set_vorbis(audio, title=None, artist=None, album=None, genre=None, year=None, track_no=None):
    """Устанавливает поля Vorbis-комментариев (FLAC/Ogg)."""
    audio.tags = audio.tags or {}
    if title is not None:
        audio["title"] = title
    if artist is not None:
        audio["artist"] = artist
    if album is not None:
        audio["album"] = album
    if genre is not None:
        audio["genre"] = genre
    if year:
        audio["date"] = str(year)
    if track_no:
        audio["tracknumber"] = str(int(track_no))


def write_cover(filepath, data):
    """Записывает обложку в файл.
    Возвращает None при успехе или строку с ошибкой."""
    ext = os.path.splitext(filepath)[1].lower()
    mime = sniff_image_mime(data)
    try:
        if ext == ".mp3":
            from mutagen.id3 import ID3, APIC, ID3NoHeaderError
            try:
                id3 = ID3(filepath)
            except ID3NoHeaderError:
                id3 = ID3()
                id3.filename = filepath
            id3.delall("APIC")
            id3.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
            id3.save()
        elif ext == ".flac":
            from mutagen.flac import FLAC, Picture
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.data = data
            audio = FLAC(filepath)
            audio.clear_pictures()
            audio.add_picture(pic)
            audio.save()
        elif ext in (".m4a", ".mp4"):
            from mutagen.mp4 import MP4, MP4Cover
            fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            audio = MP4(filepath)
            audio["covr"] = [MP4Cover(data, imageformat=fmt)]
            audio.save()
        elif ext == ".ogg":
            from mutagen.flac import Picture
            import base64
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.data = data
            from mutagen.oggvorbis import OggVorbis
            audio = OggVorbis(filepath)
            audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
            audio.save()
        elif ext == ".wma":
            from mutagen.asf import ASF
            from mutagen.asf import ASFByteArrayAttribute
            audio = ASF(filepath)
            audio["WM/Picture"] = ASFByteArrayAttribute(data)
            audio.save()
        else:
            return f"неподдерживаемый формат «{ext}»"
        _cache.pop(("cover", filepath), None)
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
