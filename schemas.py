"""Pydantic-модели запросов API."""

from typing import Optional

from pydantic import BaseModel


class MusicPathUpdate(BaseModel):
    path: str


class LyricsUpdate(BaseModel):
    text: str


class PlaylistCreate(BaseModel):
    name: str


class PlaylistTrackAdd(BaseModel):
    path: str


class MetadataUpdate(BaseModel):
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    genre: Optional[str] = None
    year: Optional[int] = None
    track_no: Optional[int] = None
    cover_url: Optional[str] = None


class WebDownloadRequest(BaseModel):
    url: str
    title: str = ""
    artist: str = ""
    thumbnail: str = ""


class WebCheckItem(BaseModel):
    title: str = ""
    artist: str = ""
    duration: int = 0


class WebCheckRequest(BaseModel):
    tracks: list[WebCheckItem] = []


class TrashRequest(BaseModel):
    replace_with: Optional[str] = None


class PlaylistDeleteRequest(BaseModel):
    mode: str = "playlist"


class MoveRequest(BaseModel):
    target_folder: Optional[str] = None


class ArtistAvatarUpdate(BaseModel):
    name: str
    avatar_url: str


class ArtistRenameRequest(BaseModel):
    name: str
    new_name: str
