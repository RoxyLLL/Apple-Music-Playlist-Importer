"""Resolve pending local imports before creating an Apple Music playlist."""

import time
from typing import List, Optional

from pydantic import BaseModel

from applemusic.client import AppleMusicClient


class SyncTrackItem(BaseModel):
    id: Optional[str] = None
    type: Optional[str] = "songs"
    title: Optional[str] = ""
    artist: Optional[str] = ""
    is_bilibili: Optional[bool] = False


class SyncRequest(BaseModel):
    playlist_name: str
    track_ids: Optional[List[str]] = []
    tracks: Optional[List[SyncTrackItem]] = []
    description: Optional[str] = "Imported by Apple Music Playlist Importer"


def sync_playlist(client: AppleMusicClient, req: SyncRequest) -> dict:
    final_track_ids = list(req.track_ids or [])
    pending = []
    for item in req.tracks or []:
        if item.is_bilibili or item.type == "bilibili_local":
            pending.append(item)
        elif item.id:
            final_track_ids.append(item.id)

    # Only retry unresolved local songs while Apple Music syncs them to iCloud.
    bilibili_added_count = 0
    for attempt in range(3):
        if not pending:
            break
        if attempt:
            time.sleep(2.0)
        current, pending = pending, []
        for item in current:
            lib_id = item.id if item.id and item.id.startswith("i.") else None
            if not lib_id:
                lib_id = client.find_library_song_id(item.title, item.artist or "")
            if lib_id:
                final_track_ids.append(lib_id)
                bilibili_added_count += 1
            else:
                pending.append(item)

    bilibili_pending_count = len(pending)
    deduped_ids = list(dict.fromkeys(tid for tid in final_track_ids if tid))
    pending_tracks_info = [
        {"title": t.title, "artist": t.artist or ""}
        for t in pending
    ]

    if not deduped_ids:
        msg = (
            f"已下载的 {bilibili_pending_count} 首 B 站本地歌曲已进入 Apple Music 自动导入目录，但 Apple Music 尚未完成云端资料库同步（通常需要 10~30 秒）。请确保 Apple Music 客户端处于打开状态，稍候片刻再次点击「同步到 Apple Music」即可自动建单。"
            if bilibili_pending_count
            else "待同步歌曲列表为空，未创建空歌单。"
        )
        return {
            "success": False,
            "playlist_id": None,
            "added_count": 0,
            "bilibili_added_count": 0,
            "bilibili_pending_count": bilibili_pending_count,
            "pending_tracks": pending_tracks_info,
            "failed_count": 0,
            "failed_ids": [],
            "message": msg,
        }

    playlist_id = client.create_playlist(name=req.playlist_name, description=req.description or "")
    if not playlist_id:
        raise RuntimeError("在 Apple Music 中创建歌单失败，请检查 Token 是否有效")

    added_count, failed_ids = client.add_tracks_to_playlist(playlist_id, deduped_ids)

    return {
        "success": True,
        "playlist_id": playlist_id,
        "added_count": added_count,
        "bilibili_added_count": bilibili_added_count,
        "bilibili_pending_count": bilibili_pending_count,
        "pending_tracks": pending_tracks_info,
        "failed_count": len(failed_ids),
        "failed_ids": failed_ids,
    }
