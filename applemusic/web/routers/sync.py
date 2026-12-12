"""Playlist import endpoint."""

import asyncio

from fastapi import APIRouter, HTTPException, Request

from applemusic.services.sync import SyncRequest, sync_playlist
from applemusic.web.dependencies import RuntimeDep, authorized_client

router = APIRouter(prefix="/api")


@router.post("/sync")
async def sync_to_apple_music(req: SyncRequest, request: Request, runtime: RuntimeDep):
    async with authorized_client(request) as client:
        try:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(runtime.pool, sync_playlist, client, req)
        except PermissionError:
            raise  # Mapped to 401 by the shared authorization dependency.
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
