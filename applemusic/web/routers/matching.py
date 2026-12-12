"""Manual search, playlist matching and rematching."""

import asyncio
from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from applemusic.matcher.scorer import TrackScorer
from applemusic.models import Playlist, SongMatchResult, Track
from applemusic.services.catalog import SEARCH_FAILURES, search_manual_catalog
from applemusic.web.dependencies import EngineDep

router = APIRouter(prefix="/api")


class MatchRequest(BaseModel):
    tracks: List[Track]
    storefront: Optional[str] = None


class SearchTrackRequest(BaseModel):
    query: str
    storefront: Optional[str] = None
    limit: int = 8
    source_title: Optional[str] = None
    source_artists: Optional[List[str]] = None
    source_album: Optional[str] = None
    source_duration_ms: Optional[int] = None


@router.post("/search-track")
def search_single_track(req: SearchTrackRequest, engines: EngineDep):
    client, _ = engines
    sf = req.storefront or client.config.storefront or "cn"
    outcome = search_manual_catalog(client, req.query, sf, req.limit)
    if outcome.kind in SEARCH_FAILURES:
        return {
            "success": False,
            "kind": outcome.kind,
            "error": outcome.safe_message or f"检索失败 ({outcome.kind})",
            "retry_after_seconds": outcome.retry_after_seconds,
            "results": [],
        }

    raw_results = outcome.tracks

    # If source track metadata is provided, compute real similarity scores
    if req.source_title:
        temp_src = Track(
            title=req.source_title,
            artists=req.source_artists or [],
            album=req.source_album,
            duration_ms=req.source_duration_ms,
        )
        scored_list = [TrackScorer.score(temp_src, r) for r in raw_results]
        scored_list.sort(key=lambda x: x.score, reverse=True)
        return {
            "success": True,
            "results": [
                {
                    "track": c.track.model_dump(),
                    "score": c.score,
                    "title_score": c.title_score,
                    "artist_score": c.artist_score,
                    "album_score": c.album_score,
                    "duration_score": c.duration_score,
                    "version_score": c.version_score,
                    "confidence": c.confidence,
                    "decision": c.decision,
                    "decision_reasons": c.decision_reasons,
                    "evidence": c.evidence.model_dump() if c.evidence else None,
                }
                for c in scored_list
            ],
        }

    return {
        "success": True,
        "results": [
            {
                "track": r.model_dump(),
                "score": 0.0,
                "confidence": "unknown",
                "decision": "review",
                "decision_reasons": ["手动检索结果（待用户选择）"],
            }
            for r in raw_results
        ],
    }


@router.post("/match")
async def match_tracks(req: MatchRequest, engines: EngineDep):
    client, engine = engines
    sf = req.storefront or client.config.storefront or "cn"

    dummy_playlist = Playlist(name="temp", tracks=req.tracks)
    results: List[SongMatchResult] = await asyncio.to_thread(
        engine.match_playlist, dummy_playlist, sf, 1
    )
    diagnostics = client.get_diagnostics(sf)
    cache_stats = client.persistent_cache.get_stats()

    return {
        "success": True,
        "results": [r.model_dump() for r in results],
        "diagnostics": diagnostics.model_dump(),
        "cache_stats": cache_stats,
    }


class RematchRequest(BaseModel):
    tracks: List[Track]
    storefront: Optional[str] = None
    relaxed_mode: bool = True
    fallback_storefronts: Optional[List[str]] = None


@router.post("/rematch")
async def rematch_tracks(req: RematchRequest, engines: EngineDep):
    client, engine = engines
    sf = req.storefront or client.config.storefront or "cn"

    results: List[SongMatchResult] = await asyncio.to_thread(
        engine.rematch_playlist,
        req.tracks,
        sf,
        req.relaxed_mode,
        req.fallback_storefronts,
        1,
    )
    diagnostics = client.get_diagnostics(sf)
    cache_stats = client.persistent_cache.get_stats()

    return {
        "success": True,
        "results": [r.model_dump() for r in results],
        "diagnostics": diagnostics.model_dump(),
        "cache_stats": cache_stats,
    }
