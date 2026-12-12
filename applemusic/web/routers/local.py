"""List and manage audio files in the local music library."""

import asyncio
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from applemusic.extractors.local_manager import (
    list_local_tracks,
    update_local_track_metadata,
    batch_delete_local_tracks,
    import_local_tracks_to_applemusic,
    get_apple_music_library_media_dir,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/local")


class UpdateLocalMetadataRequest(BaseModel):
    file_path: str
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    rename_file: Optional[bool] = False


class BatchLocalTracksRequest(BaseModel):
    file_paths: List[str]


@router.get("/songs")
async def api_list_local_songs(directory: Optional[str] = None):
    try:
        songs = await asyncio.to_thread(list_local_tracks, directory)
        active_dir = directory or get_apple_music_library_media_dir() or ""
        return {"success": True, "songs": songs, "directory": active_dir}
    except Exception as e:
        logger.exception("List local songs error: %s", e)
        return {"success": False, "detail": str(e), "songs": [], "directory": ""}


@router.post("/open-folder")
async def api_open_local_music_folder(directory: Optional[str] = None):
    target_dir = directory or get_apple_music_library_media_dir()
    if not target_dir or not os.path.isdir(target_dir):
        userprofile = os.environ.get("USERPROFILE") or str(Path.home())
        target_dir = os.path.join(userprofile, "Music", "Apple Music")
    os.makedirs(target_dir, exist_ok=True)
    norm_path = os.path.normpath(target_dir)
    try:
        if hasattr(os, "startfile"):
            os.startfile(norm_path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", norm_path])
        else:
            subprocess.Popen(["xdg-open", norm_path])
    except Exception as e:
        logger.warning("打开目录失败 (%s): %s", norm_path, e)
    return {"success": True, "path": norm_path}


@router.post("/songs/update-metadata")
async def api_update_local_metadata(req: UpdateLocalMetadataRequest):
    res = await asyncio.to_thread(
        update_local_track_metadata,
        req.file_path,
        req.title,
        req.artist,
        req.album,
        req.rename_file or False,
    )
    if not res.get("success"):
        raise HTTPException(status_code=500, detail=res.get("error", "修改元数据失败"))
    return res


@router.post("/songs/batch-delete")
async def api_batch_delete_local_songs(req: BatchLocalTracksRequest):
    success_cnt, failed = await asyncio.to_thread(batch_delete_local_tracks, req.file_paths)
    return {"success": True, "deleted_count": success_cnt, "failed_paths": failed}


@router.post("/songs/import-to-applemusic")
async def api_import_local_to_applemusic(req: BatchLocalTracksRequest):
    success_cnt, failed = await asyncio.to_thread(import_local_tracks_to_applemusic, req.file_paths)
    return {"success": True, "imported_count": success_cnt, "failed_paths": failed}
