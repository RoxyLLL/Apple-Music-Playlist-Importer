"""FastAPI dependencies for runtime state and authorized library operations."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Annotated, AsyncIterator

from fastapi import Depends, HTTPException, Request

from applemusic.client import AppleMusicClient
from applemusic.web.runtime import EnginePair, EngineProvider, WebRuntime, is_auth_rejection, token_hash

logger = logging.getLogger(__name__)


async def get_runtime(request: Request) -> WebRuntime:
    return request.app.state.runtime


async def get_engine_provider(request: Request) -> EngineProvider:
    return request.app.state.engine_provider


RuntimeDep = Annotated[WebRuntime, Depends(get_runtime)]
EngineProviderDep = Annotated[EngineProvider, Depends(get_engine_provider)]


def get_engine(provide_engine: EngineProviderDep) -> EnginePair:
    # Config loading and the initial SQLite setup can block. FastAPI runs
    # synchronous dependencies in its worker pool.
    return provide_engine()


EngineDep = Annotated[EnginePair, Depends(get_engine)]


@asynccontextmanager
async def authorized_client(request: Request) -> AsyncIterator[AppleMusicClient]:
    """Apply the same pre-check and upstream error mapping to every library operation."""
    # Enter only after FastAPI has validated the body and query parameters.
    runtime: WebRuntime = request.app.state.runtime
    client, _ = await asyncio.to_thread(request.app.state.engine_provider)
    if not client.config.media_user_token or not client.config.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="尚未授权 Apple ID: 本地未配置有效的 media-user-token，请先登录 Apple ID",
        )

    key = token_hash(client.config.media_user_token)
    cached = runtime.cached_validation(key)
    if cached and not cached[1] and is_auth_rejection(cached[2]):
        raise HTTPException(status_code=401, detail=f"Apple ID 授权失效: {cached[2]}，请重新登录")

    try:
        yield client
    except PermissionError as exc:
        logger.warning("Upstream auth rejected: %s", exc)
        if key:
            runtime.auth_cache[key] = (time.time(), False, str(exc))
        raise HTTPException(status_code=401, detail=str(exc)) from exc
