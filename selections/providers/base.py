"""Абстрактные интерфейсы провайдеров (ТЗ 10.3)."""
from abc import ABC, abstractmethod
from typing import List, Optional

from ..models import TrackCandidate, ArtistCandidate, AlbumCandidate


class RecommendationProvider(ABC):
    """Отвечает за то, ЧТО рекомендовать (каталог)."""

    @abstractmethod
    def get_popular_tracks(self, limit: int = 50) -> List[TrackCandidate]:
        ...

    @abstractmethod
    def get_similar_artists(self, artist_name: str, limit: int = 20) -> List[ArtistCandidate]:
        ...

    @abstractmethod
    def get_artist_top_tracks(self, artist_id, limit: int = 10) -> List[TrackCandidate]:
        ...

    @abstractmethod
    def search_albums(self, query: str, limit: int = 20) -> List[AlbumCandidate]:
        ...

    @abstractmethod
    def get_new_releases(self, limit: int = 30) -> List[AlbumCandidate]:
        ...


class MetadataProvider(ABC):
    """Биографии, страна, жанры (Wikipedia)."""

    @abstractmethod
    def get_artist_bio(self, name: str) -> Optional[dict]:
        """Возвращает {description, country, genres, image_url, years_active}."""
        ...
