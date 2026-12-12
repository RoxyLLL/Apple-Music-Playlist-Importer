"""Configuration, user validation and browser login endpoints."""

import asyncio
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from applemusic import __version__
from applemusic.auth import AppleMusicAuth
from applemusic.config import get_config
from applemusic.web.dependencies import RuntimeDep
from applemusic.web.runtime import is_auth_rejection, token_hash

router = APIRouter(prefix="/api")


class ConfigUpdateRequest(BaseModel):
    media_user_token: Optional[str] = None
    storefront: Optional[str] = None


@router.get("/config")
async def get_config_status(runtime: RuntimeDep):
    config = get_config()
    auth = AppleMusicAuth(config)
    is_valid, sf_info = False, "未配置"
    auth_state = "invalid"
    auth_message = None
    if config.media_user_token:
        cache_key = token_hash(config.media_user_token)
        cached = runtime.cached_validation(cache_key)
        if cached and (cached[1] or is_auth_rejection(cached[2])):
            is_valid, sf_info = cached[1], cached[2]
        else:
            is_valid, sf_info = await asyncio.to_thread(auth.validate_user_token)
            runtime.cache_validation(cache_key, is_valid, sf_info)
            if not is_valid and not is_auth_rejection(sf_info):
                auth_state = "unknown"
                auth_message = sf_info
                cached = runtime.auth_cache.get(cache_key)
                # Keep an already verified login during an upstream outage, without
                # extending its cache TTL or mistaking the outage for new validation.
                if cached and cached[1]:
                    is_valid, sf_info = True, cached[2]
        if auth_state != "unknown":
            auth_state = "valid" if is_valid else "invalid"

    masked_token = (
        config.media_user_token[:10] + "..." + config.media_user_token[-8:]
        if config.media_user_token
        else ""
    )

    return {
        "storefront": config.storefront or "cn",
        "has_token": bool(config.media_user_token),
        "token_preview": masked_token,
        "is_authorized": is_valid,
        "auth_state": auth_state,
        "detected_storefront": sf_info if is_valid else None,
        "auth_message": auth_message or (sf_info if not is_valid else "连接正常"),
        "version": f"v{__version__}",
    }


@router.post("/config")
async def update_config(req: ConfigUpdateRequest, runtime: RuntimeDep):
    config = get_config()
    if req.media_user_token is not None:
        config.media_user_token = req.media_user_token.strip()
    if req.storefront is not None:
        config.storefront = req.storefront.strip().lower()

    config.save()
    runtime.invalidate_shared_engine()

    auth = AppleMusicAuth(config)
    is_valid, info = await asyncio.to_thread(auth.validate_user_token)
    if config.media_user_token:
        cache_key = token_hash(config.media_user_token)
        runtime.cache_validation(cache_key, is_valid, info)
    return {
        "success": True,
        "is_authorized": is_valid,
        "auth_state": "valid" if is_valid else ("invalid" if not config.media_user_token or is_auth_rejection(info) else "unknown"),
        "message": info,
    }


@router.get("/auto-login/status")
def get_auto_login_status(runtime: RuntimeDep):
    """Query live status of Edge browser token capture session."""
    state = runtime.login_status()
    if state is not None:
        return state
    config = get_config()
    cached = runtime.cached_validation(token_hash(config.media_user_token))
    is_valid = bool(cached and cached[1])
    return {
        "active": False,
        "status": "idle",
        "message": "",
        "is_authorized": is_valid,
        "storefront": (cached[2] if is_valid else None) or config.storefront or "cn",
    }


@router.post("/auto-login/cancel")
def cancel_auto_login(runtime: RuntimeDep):
    """Cancel and terminate running browser token capture session."""
    runtime.cancel_login()
    return {"success": True, "message": "已取消自动登录"}


@router.post("/auto-login")
def trigger_auto_login(runtime: RuntimeDep):
    """Launch Edge browser in background to automatically capture media-user-token."""
    existing = runtime.start_login()
    return {
        "success": True,
        "active": True,
        "message": (
            existing.get("message") or "正在监听浏览器登录..."
            if existing is not None
            else "已成功唤起 Edge 浏览器，请在弹出的 Apple Music 网页中登录您的 Apple ID..."
        ),
    }
