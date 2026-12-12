from unittest.mock import Mock

import pytest

from applemusic.services import bilibili


@pytest.fixture
def client(monkeypatch):
    client = Mock()
    client.config.is_authorized.return_value = False
    client.find_library_song_id.return_value = None
    for function in (
        "find_existing_bilibili_audio",
        "get_apple_music_library_media_dir",
        "ensure_auto_imported",
        "search_bilibili",
        "download_bilibili_audio",
    ):
        monkeypatch.setattr(bilibili, function, Mock(return_value=None))
    return client


def test_cloud_library_hit_skips_local_lookup_and_search(client):
    client.config.is_authorized.return_value = True
    client.find_library_song_id.return_value = "i.123"

    result = bilibili.download_missing_track(
        client, "歌曲", None, None,
        auto_import=True, use_candidate_cover=True, quality_error="手动确认",
    )

    assert result == {
        "success": True,
        "title": "歌曲",
        "artist": None,
        "already_in_library": True,
        "lib_id": "i.123",
        "message": "已在 Apple Music 个人资料库中找到本地音源",
    }
    client.find_library_song_id.assert_called_once_with("歌曲", "")
    bilibili.find_existing_bilibili_audio.assert_not_called()
    bilibili.search_bilibili.assert_not_called()


@pytest.mark.parametrize(
    ("in_library", "auto_import", "should_import"),
    [(True, True, False), (False, True, True), (False, False, False)],
)
def test_local_track_is_reused(client, tmp_path, in_library, auto_import, should_import):
    media_dir = tmp_path / "Media"
    media_dir.mkdir()
    # Use names sharing a prefix to ensure sibling folders stay outside the library.
    local_dir = media_dir if in_library else tmp_path / "Media Backup"
    local_dir.mkdir(exist_ok=True)
    local_file = local_dir / "歌曲.m4a"
    local_file.touch()
    bilibili.get_apple_music_library_media_dir.return_value = str(media_dir)
    bilibili.find_existing_bilibili_audio.return_value = str(local_file)

    result = bilibili.download_missing_track(
        client, "歌曲", "歌手", "专辑",
        auto_import=auto_import, use_candidate_cover=False, quality_error="手动确认",
    )

    assert result["success"] is True
    assert result["already_downloaded"] is True
    assert result["local_path"] == str(local_file)
    if should_import:
        bilibili.ensure_auto_imported.assert_called_once_with(str(local_file), "歌曲", "歌手")
    else:
        bilibili.ensure_auto_imported.assert_not_called()
    bilibili.search_bilibili.assert_not_called()


@pytest.mark.parametrize("tier", [3, 4, None])
def test_lower_quality_candidate_requires_confirmation(client, tier):
    candidate = {"bvid": "BV1", "match_reason": "翻唱"}
    if tier is not None:
        candidate["tier"] = tier
    bilibili.search_bilibili.return_value = [candidate]

    result = bilibili.download_missing_track(
        client, "歌曲", "歌手", None,
        auto_import=True, use_candidate_cover=True, quality_error="手动确认",
    )

    assert result == {
        "success": False,
        "title": "歌曲",
        "artist": "歌手",
        "minimum_quality_met": False,
        "tier": tier,
        "match_reason": "翻唱",
        "error": "手动确认",
        "requires_manual_confirmation": True,
        "candidates": [candidate],
    }
    bilibili.download_bilibili_audio.assert_not_called()


@pytest.mark.parametrize(
    ("tier", "use_candidate_cover", "cover_url"),
    [(1, True, "https://example.com/cover.jpg"), (2, False, "")],
)
def test_eligible_candidate_forwards_download_options(client, tier, use_candidate_cover, cover_url):
    bilibili.search_bilibili.return_value = [
        {"bvid": "BV1", "tier": tier, "pic": "https://example.com/cover.jpg"},
    ]
    download_result = {"success": True, "path": "audio.m4a"}
    bilibili.download_bilibili_audio.return_value = download_result

    result = bilibili.download_missing_track(
        client, "歌曲", None, "",
        auto_import=False, use_candidate_cover=use_candidate_cover, quality_error="手动确认",
    )

    bilibili.search_bilibili.assert_called_once_with("歌曲", "", limit=3)
    bilibili.download_bilibili_audio.assert_called_once_with(
        bvid="BV1",
        target_title="歌曲",
        target_artist="",
        target_album="Bilibili 视频提取",
        cover_url=cover_url,
        auto_import_to_apple_music=False,
    )
    assert result is download_result
