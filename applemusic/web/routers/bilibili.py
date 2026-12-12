"""Bilibili audio search, download, and automatic completion endpoints."""

import asyncio
import logging
import os
import subprocess
import sys
from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from applemusic.extractors.bilibili_downloader import (
    download_bilibili_audio,
    get_apple_music_auto_add_dir,
    get_backup_download_dir,
    search_bilibili,
)
from applemusic.models import Track
from applemusic.services.bilibili import download_missing_track
from applemusic.web.dependencies import EngineProviderDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bilibili")


class BilibiliSearchRequest(BaseModel):
    title: str
    artist: Optional[str] = ""
    limit: Optional[int] = 6


class BilibiliDownloadRequest(BaseModel):
    bvid: str
    title: str
    artist: str
    album: Optional[str] = ""
    cover_url: Optional[str] = ""
    auto_import: Optional[bool] = True


class BilibiliBatchDownloadRequest(BaseModel):
    tracks: List[Track]
    auto_import: Optional[bool] = True


class BilibiliSingleAutoRequest(BaseModel):
    title: str
    artist: Optional[str] = ""
    album: Optional[str] = ""
    auto_import: Optional[bool] = True


@router.post("/search")
async def api_bilibili_search(req: BilibiliSearchRequest):
    candidates = await asyncio.to_thread(
        search_bilibili, req.title, req.artist or "", req.limit or 6
    )
    return {"success": True, "candidates": candidates}


@router.post("/download")
async def api_bilibili_download(req: BilibiliDownloadRequest, provide_engine: EngineProviderDep):
    client, _ = provide_engine()
    result = await asyncio.to_thread(
        download_bilibili_audio,
        bvid=req.bvid,
        target_title=req.title,
        target_artist=req.artist,
        target_album=req.album or "",
        cover_url=req.cover_url or "",
        auto_import_to_apple_music=req.auto_import is not False,
    )
    if result.get("success") and client.config.is_authorized():
        try:
            lib_id = await asyncio.to_thread(client.find_library_song_id, req.title, req.artist or "")
            if lib_id:
                result["lib_id"] = lib_id
                result["already_in_library"] = True
        except Exception as error:
            logger.warning("检查新下载音源资料库状态失败: %s", error)
    return result


@router.post("/batch-download")
async def api_bilibili_batch_download(
    req: BilibiliBatchDownloadRequest, provide_engine: EngineProviderDep,
):
    def download_batch():
        try:
            client, _ = provide_engine()
            results = []
            for track in req.tracks:
                try:
                    result = download_missing_track(
                        client,
                        track.title,
                        track.artist_str,
                        track.album,
                        auto_import=req.auto_import is not False,
                        use_candidate_cover=False,
                        quality_error="最高候选为翻唱或杂音视频（未达自动下载标准），请点击候选弹窗手动选择",
                    )
                except Exception as error:
                    logger.exception("Batch single track error (%s): %s", track.title, error)
                    result = {
                        "success": False,
                        "title": track.title,
                        "artist": track.artist_str,
                        "error": f"处理异常: {error}",
                    }
                results.append(result)
            return results
        except Exception as error:
            logger.exception("Bilibili batch download error: %s", error)
            return [{"success": False, "title": "批量处理异常", "error": str(error)}]

    results = await asyncio.to_thread(download_batch)
    return {"success": True, "results": results}


@router.post("/download-single-auto")
async def api_bilibili_download_single_auto(
    req: BilibiliSingleAutoRequest, provide_engine: EngineProviderDep,
):
    def download_single():
        try:
            client, _ = provide_engine()
            return download_missing_track(
                client,
                req.title,
                req.artist,
                req.album,
                auto_import=req.auto_import is not False,
                use_candidate_cover=True,
                quality_error="最高候选为翻唱或非官方杂音视频，未达自动导入标准，请手动打开候选窗口确认",
            )
        except Exception as error:
            logger.exception("Bilibili download single auto error: %s", error)
            return {
                "success": False,
                "title": req.title,
                "artist": req.artist,
                "error": f"补全异常: {error}",
            }

    return await asyncio.to_thread(download_single)


@router.post("/open-folder")
async def api_bilibili_open_folder():
    auto_dir = get_apple_music_auto_add_dir()
    target_dir = auto_dir if (auto_dir and os.path.isdir(auto_dir)) else get_backup_download_dir()
    os.makedirs(target_dir, exist_ok=True)
    norm_path = os.path.normpath(target_dir)
    try:
        if hasattr(os, "startfile"):
            os.startfile(norm_path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", norm_path])
        else:
            subprocess.Popen(["xdg-open", norm_path])
    except Exception as error:
        logger.warning("打开目录失败 (%s): %s", norm_path, error)
    return {"success": True, "path": norm_path}
