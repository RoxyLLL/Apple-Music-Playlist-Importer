"""Apple Music user library and playlist management."""

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from applemusic.web.dependencies import authorized_client

router = APIRouter(prefix="/api/user")


class UpdatePlaylistRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class BatchDeletePlaylistsRequest(BaseModel):
    playlist_ids: List[str]


class BatchDeleteSongsRequest(BaseModel):
    song_ids: List[str]


@router.get("/playlists")
async def api_get_user_playlists(request: Request, limit: int = 100, offset: int = 0):
    async with authorized_client(request) as client:
        playlists = await asyncio.to_thread(client.get_user_playlists, limit, offset)
        return {"success": True, "playlists": playlists}


class PlaylistTracksActionRequest(BaseModel):
    track_ids: List[str]


@router.get("/playlists/{playlist_id}/tracks")
async def api_get_playlist_tracks(request: Request, playlist_id: str, limit: int = 100, fetch_all: bool = True):
    async with authorized_client(request) as client:
        tracks = await asyncio.to_thread(client.get_playlist_tracks, playlist_id, limit, fetch_all)
        return {"success": True, "tracks": tracks, "total": len(tracks)}


@router.delete("/playlists/{playlist_id}/tracks")
async def api_delete_playlist_tracks(request: Request, playlist_id: str, req: PlaylistTracksActionRequest):
    async with authorized_client(request) as client:
        deleted_cnt, failed = await asyncio.to_thread(
            client.delete_playlist_tracks, playlist_id, req.track_ids
        )
        return {"success": True, "deleted_count": deleted_cnt, "failed_ids": failed}


@router.post("/playlists/{playlist_id}/tracks")
async def api_add_playlist_tracks(request: Request, playlist_id: str, req: PlaylistTracksActionRequest):
    async with authorized_client(request) as client:
        added_cnt, failed = await asyncio.to_thread(
            client.add_playlist_tracks, playlist_id, req.track_ids
        )
        return {"success": True, "added_count": added_cnt, "failed_ids": failed}


class AddLocalTracksToPlaylistRequest(BaseModel):
    tracks: List[Dict[str, Any]]  # [{"title": str, "artist": str, "file_path": str}]


@router.post("/playlists/{playlist_id}/add-local-tracks")
async def api_add_local_tracks_to_playlist(request: Request, playlist_id: str, req: AddLocalTracksToPlaylistRequest):
    async with authorized_client(request) as client:
        added_count = 0
        failed_titles = []
        track_ids_to_add = []

        for t in req.tracks:
            title = t.get("title") or ""
            artist = t.get("artist") or ""
            lib_id = await asyncio.to_thread(client.find_library_song_id, title, artist)
            if not lib_id and title:
                try:
                    cat_res = await asyncio.to_thread(
                        client.search_catalog, f"{title} {artist}".strip(), limit=1
                    )
                    if cat_res and cat_res.tracks:
                        lib_id = cat_res.tracks[0].id
                except PermissionError:
                    raise
                except Exception:
                    pass
            if lib_id:
                track_ids_to_add.append(lib_id)
            else:
                failed_titles.append(title or "未知歌曲")

        if track_ids_to_add:
            success_cnt, failed = await asyncio.to_thread(
                client.add_playlist_tracks, playlist_id, track_ids_to_add
            )
            added_count = success_cnt

        return {"success": True, "added_count": added_count, "failed_titles": failed_titles}


@router.patch("/playlists/{playlist_id}")
async def api_update_playlist(request: Request, playlist_id: str, req: UpdatePlaylistRequest):
    async with authorized_client(request) as client:
        ok = await asyncio.to_thread(client.update_playlist, playlist_id, req.name, req.description)
        if not ok:
            raise HTTPException(status_code=500, detail="修改歌单失败")
        return {"success": True}


@router.delete("/playlists/{playlist_id}")
async def api_delete_playlist(request: Request, playlist_id: str):
    async with authorized_client(request) as client:
        ok = await asyncio.to_thread(client.delete_playlist, playlist_id)
        if not ok:
            raise HTTPException(status_code=500, detail="删除歌单失败")
        return {"success": True}


@router.post("/playlists/batch-delete")
async def api_batch_delete_playlists(request: Request, req: BatchDeletePlaylistsRequest):
    async with authorized_client(request) as client:
        success_cnt, failed = await asyncio.to_thread(client.batch_delete_playlists, req.playlist_ids)
        return {"success": True, "deleted_count": success_cnt, "failed_ids": failed}


@router.get("/library/songs")
async def api_get_library_songs(
    request: Request,
    limit: int = 100,
    offset: int = 0,
    fetch_all: bool = False,
    sort: Optional[str] = "-dateAdded",
):
    async with authorized_client(request) as client:
        songs = await asyncio.to_thread(client.get_library_songs, limit, offset, fetch_all, 5000, sort)
        return {"success": True, "songs": songs, "total": len(songs)}


@router.get("/library/search")
async def api_search_library_songs(request: Request, term: str, limit: int = 100):
    async with authorized_client(request) as client:
        songs = await asyncio.to_thread(client.search_library_songs, term, limit)
        return {"success": True, "songs": songs}


@router.delete("/library/songs/{song_id}")
async def api_delete_library_song(request: Request, song_id: str):
    async with authorized_client(request) as client:
        ok = await asyncio.to_thread(client.delete_library_song, song_id)
        if not ok:
            raise HTTPException(status_code=500, detail="从资料库删除歌曲失败")
        return {"success": True}


@router.post("/library/songs/batch-delete")
async def api_batch_delete_library_songs(request: Request, req: BatchDeleteSongsRequest):
    async with authorized_client(request) as client:
        success_cnt, failed = await asyncio.to_thread(client.batch_delete_library_songs, req.song_ids)
        return {"success": True, "deleted_count": success_cnt, "failed_ids": failed}
