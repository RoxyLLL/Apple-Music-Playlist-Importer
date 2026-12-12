"""Catalog diagnostics, preflight checks and cache maintenance."""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from applemusic.web.dependencies import EngineDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


class PreflightRequest(BaseModel):
    storefront: Optional[str] = None


@router.post("/preflight")
def api_preflight_check(engine: EngineDep, req: Optional[PreflightRequest] = None):
    client, _ = engine
    sf = req.storefront if req and req.storefront else client.config.storefront or "cn"
    return client.preflight_check(sf)


@router.get("/diagnostics")
def api_get_diagnostics(engine: EngineDep, storefront: Optional[str] = None):
    client, _ = engine
    sf = storefront or client.config.storefront or "cn"
    summary = client.get_diagnostics(sf)
    return {"success": True, "diagnostics": summary.model_dump()}


@router.post("/diagnostics/reset")
def api_reset_diagnostics(engine: EngineDep):
    client, _ = engine
    client.reset_diagnostics()
    return {"success": True, "message": "诊断指标已重置"}


@router.get("/cache/stats")
def get_cache_stats(engine: EngineDep):
    client, _ = engine
    return {
        "success": True,
        "stats": client.persistent_cache.get_stats(),
    }


@router.post("/cache/clear")
def clear_cache(engine: EngineDep):
    """清理过期缓存（保留有效缓存）。"""
    client, _ = engine
    cat_del, mat_del = client.persistent_cache.clear_expired()
    return {
        "success": True,
        "message": "已清理过期缓存",
        "cleared_catalog": cat_del,
        "cleared_match": mat_del,
        "stats": client.persistent_cache.get_stats(),
    }


@router.post("/cache/clear-local")
def clear_local_cache(engine: EngineDep):
    """
    清除本地检索缓存：
    1. 在单个 SQLite 事务中删除 catalog_cache、equivalence_cache 以及非 user_confirmed 的 match_cache。
    2. 清空 AppleMusicClient 内存检索与建议词缓存。
    3. 严格保留 user_confirmed、授权令牌、配置、云端资料库及本地音频。
    """
    client, _ = engine
    try:
        deleted = client.clear_local_search_cache()
        stats = client.persistent_cache.get_stats()
    except Exception as e:
        logger.error("Failed to clear local search cache: %s", e, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"清除本地缓存失败: {str(e)}"
        )

    return {
        "success": True,
        "message": "已清除本机检索结果、跨区等价与自动匹配缓存",
        "deleted": {
            "catalog": deleted.get("catalog_deleted", 0),
            "equivalence": deleted.get("equivalence_deleted", 0),
            "match": deleted.get("match_deleted", 0),
            "memory": deleted.get("memory_deleted", 0),
        },
        "stats": stats,
    }
