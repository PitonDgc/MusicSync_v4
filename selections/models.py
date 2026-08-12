"""Модели кандидатов и вспомогательные типы модуля «Подборки»."""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class TrackCandidate:
    key: str
    title: str
    artist: str
    album: Optional[str] = None
    duration: int = 0
    year: Optional[int] = None
    cover_url: Optional[str] = None
    source_url: str = ""
    popularity: Optional[float] = None
    genres: Optional[List[str]] = None
    deezer_id: Optional[int] = None
    deezer_artist_id: Optional[int] = None
    preview_url: Optional[str] = None
    isrc: str = ""
    category: Optional[str] = None
    artist_key: Optional[str] = None
    source: str = "deezer"


@dataclass
class ArtistCandidate:
    key: str
    name: str
    image_url: Optional[str] = None
    genres: Optional[List[str]] = None
    country: Optional[str] = None
    description: Optional[str] = None
    years_active: Optional[str] = None
    fans: Optional[int] = None
    deezer_id: Optional[int] = None
    similar_to: Optional[str] = None
    category: Optional[str] = None


@dataclass
class AlbumCandidate:
    key: str
    title: str
    artist: str
    year: Optional[int] = None
    cover_url: Optional[str] = None
    description: Optional[str] = None
    tracks: List[TrackCandidate] = field(default_factory=list)
    deezer_id: Optional[int] = None
    collection_id: Optional[int] = None
    artist_key: Optional[str] = None
    source_url: str = ""
    category: Optional[str] = None


# Статусы дня (ТЗ 3).
STATUS_PENDING = "pending"
STATUS_GENERATING = "generating"
STATUS_READY = "ready"
STATUS_PARTIAL = "partial"
STATUS_FAILED = "failed"
