"""Find or download a Bilibili audio replacement for a missing track."""

import os
from typing import Any

from applemusic.client import AppleMusicClient
from applemusic.extractors.bilibili_downloader import (
    download_bilibili_audio,
    ensure_auto_imported,
    find_existing_bilibili_audio,
    search_bilibili,
)
from applemusic.extractors.local_manager import get_apple_music_library_media_dir


def _is_in_music_library(file_path: str) -> bool:
    media_dir = get_apple_music_library_media_dir()
    if not media_dir or not os.path.exists(file_path):
        return False
    try:
        media_dir = os.path.abspath(media_dir)
        return os.path.commonpath([os.path.abspath(file_path), media_dir]) == media_dir
    except Exception:  # Windows paths may be on different drives.
        return False


def download_missing_track(
    client: AppleMusicClient,
    title: str,
    artist: str | None,
    album: str | None,
    *,
    auto_import: bool,
    use_candidate_cover: bool,
    quality_error: str,
) -> dict[str, Any]:
    """Reuse cloud or local audio before searching for an eligible video."""
    artist_query = artist or ""
    track_fields = {"title": title, "artist": artist}

    if client.config.is_authorized():
        lib_id = client.find_library_song_id(title, artist_query)
        if lib_id:
            return {
                "success": True,
                **track_fields,
                "already_in_library": True,
                "lib_id": lib_id,
                "message": "已在 Apple Music 个人资料库中找到本地音源",
            }

    local_file = find_existing_bilibili_audio(title, artist_query)
    if local_file:
        is_in_library = _is_in_music_library(local_file)
        if auto_import and not is_in_library:
            ensure_auto_imported(local_file, title, artist_query)
        message = (
            "Apple Music 资料库中已存在该本地音源"
            if is_in_library
            else "本地已存在该歌曲音频，已放入 Apple Music 自动导入目录"
        )
        return {
            "success": True,
            **track_fields,
            "already_downloaded": True,
            "local_path": local_file,
            "message": message,
        }

    candidates = search_bilibili(title, artist_query, limit=3)
    if not candidates:
        return {"success": False, **track_fields, "error": "B 站未检索到相关视频"}

    top = candidates[0]
    # Only tier 1 and 2 may be downloaded automatically.
    if top.get("tier", 4) > 2:
        return {
            "success": False,
            **track_fields,
            "minimum_quality_met": False,
            "tier": top.get("tier"),
            "match_reason": top.get("match_reason"),
            "error": quality_error,
            "requires_manual_confirmation": True,
            "candidates": candidates,
        }

    return download_bilibili_audio(
        bvid=top["bvid"],
        target_title=title,
        target_artist=artist_query,
        target_album=album or "Bilibili 视频提取",
        cover_url=top.get("pic", "") if use_candidate_cover else "",
        auto_import_to_apple_music=auto_import,
    )
