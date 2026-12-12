"""Accept playlists from shared links, pasted text, or uploaded files."""

import asyncio
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from applemusic.extractors import LocalFileExtractor, get_extractor_for
from applemusic.models import Playlist, Track

router = APIRouter(prefix="/api")


class ParseRequest(BaseModel):
    source: Optional[str] = None
    url: Optional[str] = None
    text: Optional[str] = None
    custom_text: Optional[str] = None
    playlist_name: Optional[str] = None


class UploadFileRequest(BaseModel):
    filename: str
    content: str


def _playlist_response(playlist: Playlist, *, include_cover: bool = False) -> dict:
    playlist_data = {
        "name": playlist.name,
        "description": playlist.description,
        "source": playlist.source,
        "track_count": playlist.track_count,
        "tracks": [track.model_dump() for track in playlist.tracks],
    }
    if include_cover:
        playlist_data["cover_url"] = playlist.cover_url
    # Retain both response forms for existing clients.
    return {"success": True, **playlist_data, "playlist": playlist_data}


@router.post("/parse")
async def parse_playlist(req: ParseRequest):
    source = (req.source or req.url or "").strip()
    if not source:
        raise HTTPException(status_code=400, detail="请输入歌单链接或内容")

    extractor = get_extractor_for(source)
    if not extractor:
        raise HTTPException(
            status_code=400,
            detail="无法识别输入来源，请提供有效的网易云、QQ音乐、Spotify链接或本地文件",
        )

    try:
        playlist = await asyncio.to_thread(extractor.extract, source)
        return _playlist_response(playlist, include_cover=True)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解析歌单失败: {str(e)}")


@router.post("/parse-text")
async def parse_text_lines(req: ParseRequest):
    text = (req.source or req.text or req.custom_text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="内容不能为空")
    tracks = []
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if " - " in line:
            title_part, artist_part = line.split(" - ", 1)
            title = title_part.strip()
            artists = [a.strip() for a in artist_part.split("/") if a.strip()]
        else:
            title = line
            artists = []
        tracks.append(Track(title=title, artists=artists, source="pasted_text"))

    if not tracks:
        raise HTTPException(status_code=400, detail="未解析到有效歌曲行，格式如：晴天 - 周杰伦")

    return _playlist_response(Playlist(
        name=req.playlist_name or "自定义导入歌单",
        description="从粘贴文本导入",
        source="文本粘贴",
        tracks=tracks,
    ))


@router.post("/upload-file")
async def upload_file(req: UploadFileRequest):
    suffix = Path(req.filename or "playlist.txt").suffix.lower()
    if suffix not in (".txt", ".csv"):
        raise HTTPException(status_code=400, detail="仅支持上传 .txt 或 .csv 格式歌单文件")

    with tempfile.TemporaryDirectory() as temp_dir:
        temp_file = Path(temp_dir) / f"playlist{suffix}"
        temp_file.write_text(req.content, encoding="utf-8")
        playlist = LocalFileExtractor().extract(str(temp_file))

    playlist.name = Path(req.filename).stem
    playlist.description = f"从文件 {req.filename} 上传导入"
    playlist.source = "本地文件"
    return _playlist_response(playlist)
