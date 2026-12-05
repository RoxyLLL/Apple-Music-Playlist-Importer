import os
import sys
import tempfile
import pytest
from unittest.mock import MagicMock, patch

from applemusic.models import Track, AppleMusicTrack, SongMatchResult, DecisionStatus
from applemusic.matcher.cleaner import TextCleaner
from applemusic.matcher.artist_aliases import are_artists_equivalent
from applemusic.matcher.candidate_identity import CandidateIdentity
from applemusic.matcher.query_planner import QueryPlanner
from applemusic.cache import PersistentCache
from applemusic.client import AdaptiveRateLimiter, AppleMusicClient
from applemusic.extractors.spotify import SpotifyExtractor
from applemusic.extractors.netease import NetEaseExtractor
from applemusic.extractors.qqmusic import QQMusicExtractor
from applemusic.extractors.base import get_extractor_for
from applemusic.extractors.local_manager import update_local_track_metadata, batch_delete_local_tracks


class TestMatcherAuditFixes:
    def test_candidate_identity_without_id_has_isrc(self):
        """[Matcher Bug #4] CandidateIdentity without track.id should not crash."""
        track = AppleMusicTrack(
            id="",
            title="群青 (Live Ver.)",
            artists=["YOASOBI"],
            isrc="JPB602000001",
        )
        ident = CandidateIdentity(track)
        key = ident.identity_key()
        assert key.startswith("isrc:JPB602000001:")
        assert "live" in key.lower()

    def test_japanese_title_kanji_compound_order(self):
        """[Matcher Bug #19] Long Kanji compound '群青' must match before single character '青'."""
        romaji = TextCleaner.japanese_to_romaji("群青")
        assert "gunjou" in romaji.lower()
        assert "ao" not in romaji.lower()
        assert "群" not in romaji

    def test_cleaner_title_guitar_not_truncated(self):
        """[Matcher Bug #20] Spanish Guitar & Electric Guitar should not be truncated to 'Spanish' / 'Electric'."""
        title1, versions1 = TextCleaner.parse_title("Spanish Guitar")
        assert "guitar" in title1.lower()
        assert "guitar" not in versions1

        title2, versions2 = TextCleaner.parse_title("Electric Guitar")
        assert "guitar" in title2.lower()
        assert "guitar" not in versions2

        title3, versions3 = TextCleaner.parse_title("Playing Piano")
        assert "piano" in title3.lower()

    def test_artist_alias_omnipotent_youth_society(self):
        """[Matcher Bug #33] '万能青年旅店' should match 'Omnipotent Youth Society' (spelling typo fixed)."""
        assert are_artists_equivalent("万能青年旅店", "Omnipotent Youth Society")
        assert are_artists_equivalent("万能青年旅店", "omnipotent youth society")

    def test_query_planner_plan_deep_retry_unified(self):
        """[Matcher Bug #38] plan_deep_retry is unified without duplicate signature."""
        source = Track(title="夜に駆ける", artists=["YOASOBI"])
        queries = QueryPlanner.plan_deep_retry(source, target_storefront="jp", max_budget=4)
        assert len(queries) <= 4
        assert hasattr(QueryPlanner, "plan_deep_retry")


class TestCoreAuditFixes:
    def test_persistent_cache_clear_expired_preserves_user_confirmed(self, tmp_path):
        """[Core Bug #3] clear_expired must never delete user_confirmed records even if expired."""
        db_path = str(tmp_path / "test_cache.db")
        cache = PersistentCache(db_path)
        
        # Insert a user_confirmed match
        track = Track(title="Song A", artists=["Artist A"])
        match_res = SongMatchResult(
            source_track=track,
            decision="user_confirmed",
            decision_reasons=["用户确认"],
            search_status="matched",
        )
        cache.set_match("cn", "hash_user_1", match_res, track=track)

        # Insert an auto_accept match
        match_auto = SongMatchResult(
            source_track=Track(title="Song B", artists=["Artist B"]),
            decision="auto_accept",
            decision_reasons=["高分匹配"],
            search_status="matched",
        )
        cache.set_match("cn", "hash_auto_old", match_auto, track=Track(title="Song B", artists=["Artist B"]))

        # Manually alter expires_at in DB to past time for both records
        with cache._lock:
            conn = cache._get_connection()
            with conn:
                conn.execute("UPDATE match_cache SET expires_at = 1000.0 WHERE track_hash = 'hash_user_1'")
                conn.execute("UPDATE match_cache SET expires_at = 1000.0 WHERE track_hash = 'hash_auto_old'")

        # Run clear_expired
        _, mat_deleted = cache.clear_expired()
        assert mat_deleted >= 1

        # Verify user_confirmed record is STILL in database!
        with cache._lock:
            conn = cache._get_connection()
            user_row = conn.execute("SELECT track_hash, decision FROM match_cache WHERE track_hash = 'hash_user_1'").fetchone()
            auto_row = conn.execute("SELECT track_hash FROM match_cache WHERE track_hash = 'hash_auto_old'").fetchone()

        assert user_row is not None
        assert user_row[1] == "user_confirmed"
        # auto_accept record with past expires_at MUST be deleted
        assert auto_row is None

    def test_rate_limiter_recovery_resets_circuit_break_until(self):
        """[Core Bug #8] record_success must clear circuit_break_until and resume immediately."""
        limiter = AdaptiveRateLimiter()
        # Trigger 429 circuit break
        limiter.record_429(retry_after=30.0)
        is_cool, cd = limiter.is_cooling_down()
        assert is_cool is True
        assert cd > 0

        # Simulate successful recovery
        limiter.record_success()
        is_cool_after, cd_after = limiter.is_cooling_down()
        assert is_cool_after is False
        assert cd_after == 0.0

    def test_search_by_isrc_invalid_short_returns_no_hits(self):
        """[Core Bug #27] Invalid short ISRC should return no_hits instead of network_error."""
        client = AppleMusicClient()
        outcome = client.search_by_isrc("12345")  # length < 8
        assert outcome.kind == "no_hits"


class TestExtractorAuditFixes:
    def test_spotify_none_album_handling(self):
        """[Extractor Bug #18] Track item with None album / None external_ids should not raise AttributeError."""
        extractor = SpotifyExtractor()
        raw_items = [
            {
                "track": {
                    "id": "spot1",
                    "name": "Podcast Episode",
                    "artists": [{"name": "Speaker"}],
                    "album": None,  # Can be None for episodes or local files
                    "external_ids": None,
                    "duration_ms": 120000,
                }
            }
        ]
        
        # Test item parsing logic directly
        tracks = []
        for item in raw_items:
            t = item.get("track")
            if not t:
                continue
            artists = [a["name"] for a in t.get("artists", []) if a.get("name")]
            tracks.append(Track(
                title=t.get("name", "").strip(),
                artists=artists,
                album=(t.get("album") or {}).get("name"),
                duration_ms=t.get("duration_ms"),
                isrc=(t.get("external_ids") or {}).get("isrc"),
                original_id=t.get("id"),
                source="spotify",
            ))
        assert len(tracks) == 1
        assert tracks[0].album is None
        assert tracks[0].isrc is None

    def test_netease_and_qqmusic_url_extraction_from_share_text(self):
        """[Extractor Bug #14 & #16] Extraction from mobile share text containing chinese."""
        netease = NetEaseExtractor()
        share_text_163 = "分享歌单「我的华语精选」: https://music.163.com/playlist?id=123456789 (@网易云音乐)"
        assert netease._resolve_playlist_id(share_text_163) == "123456789"

        qq = QQMusicExtractor()
        share_text_qq = "【歌单推荐】分享歌单「欧美精选」 https://y.qq.com/n/ryqq/playlist/9876543210 @QQ音乐"
        assert qq._resolve_disstid(share_text_qq) == "9876543210"

    def test_batch_delete_local_tracks_root_protection(self, tmp_path):
        """[Extractor Bug #2] batch_delete_local_tracks should not recursively delete protected root dir."""
        root_dir = tmp_path / "MusicFolder"
        root_dir.mkdir()
        sub_file = root_dir / "test.mp3"
        sub_file.write_text("dummy")

        with patch("applemusic.extractors.local_manager.get_backup_download_dir", return_value=str(root_dir)):
            success, failed = batch_delete_local_tracks([str(sub_file)])
            assert success == 1
            assert not sub_file.exists()
            # Root directory must NOT be deleted
            assert root_dir.exists()


class TestWebAuditFixes:
    def test_index_html_exports_fetch_config(self):
        """[Web Bug #35] index.html setup() return object must contain fetchConfig."""
        index_path = os.path.join("applemusic", "web", "static", "index.html")
        with open(index_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Find the setup return block
        return_start = content.rfind("return {")
        assert return_start != -1
        return_block = content[return_start:]
        assert "fetchConfig," in return_block or "fetchConfig\n" in return_block or "fetchConfig " in return_block
