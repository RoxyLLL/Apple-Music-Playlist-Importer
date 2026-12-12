"""Integration contracts for the Web application factory and its lifespan."""

import threading
from unittest.mock import Mock, call, patch

import pytest
from fastapi.testclient import TestClient

from applemusic.auto_token import BrowserTokenCapturer
from applemusic.config import Config
from applemusic.web.app import create_app


def test_session_and_authorization_cache_are_local_to_each_app():
    client = Mock(config=Config(media_user_token="test-library-token"))
    client.get_user_playlists.side_effect = [PermissionError("HTTP 401"), []]
    provider = Mock(return_value=(client, Mock()))
    first = create_app(engine_provider=provider)
    second = create_app(engine_provider=provider)

    with TestClient(first) as a, TestClient(second) as b:
        index = a.get("/")
        token = index.cookies["app_token"]
        assert token in index.text
        assert b.get("/api/user/playlists", headers={"X-App-Token": token}).status_code == 403
        provider.assert_not_called()
        assert a.get("/api/user/playlists").status_code == 401
        assert a.get("/api/user/playlists").status_code == 401
        client.get_user_playlists.assert_called_once()
        b.get("/")
        assert b.get("/api/user/playlists").json() == {"success": True, "playlists": []}


@pytest.mark.parametrize(("method", "url"), [
    ("POST", "/api/sync"),
    ("POST", "/api/user/playlists/p.1/tracks"),
    ("GET", "/api/user/playlists?limit=text"),
])
def test_invalid_library_requests_do_not_start_authorization(method, url):
    provider = Mock(side_effect=AssertionError("invalid requests must not load user configuration"))
    with TestClient(create_app(engine_provider=provider)) as api:
        api.get("/")
        response = api.request(method, url, json={})
        assert response.status_code == 422
        provider.assert_not_called()


def test_sync_retries_only_unresolved_tracks_and_preserves_id_order():
    client = Mock(config=Config(media_user_token="test-library-token"))
    client.find_library_song_id.side_effect = [None, None, "i.late", None, None]
    client.create_playlist.return_value = "p.new"
    client.add_tracks_to_playlist.return_value = 3, ["2"]
    app = create_app(engine_provider=lambda: (client, Mock()))
    with TestClient(app) as api, patch("applemusic.services.sync.time.sleep") as sleep:
        api.get("/")
        response = api.post("/api/sync", json={
            "playlist_name": "Demo",
            "track_ids": ["1", "2", "1"],
            "tracks": [
                {"id": "2"}, {"id": "i.known", "is_bilibili": True},
                {"title": "Late", "artist": "A", "type": "bilibili_local"},
                {"title": "Pending", "is_bilibili": True},
            ],
        })
    assert response.status_code == 200
    client.add_tracks_to_playlist.assert_called_once_with("p.new", ["1", "2", "i.known", "i.late"])
    assert client.find_library_song_id.call_args_list == [
        call("Late", "A"), call("Pending", ""), call("Late", "A"),
        call("Pending", ""), call("Pending", ""),
    ]
    assert sleep.call_args_list == [call(2.0), call(2.0)]
    assert response.json() == {
        "success": True, "playlist_id": "p.new", "added_count": 3,
        "bilibili_added_count": 2, "bilibili_pending_count": 1,
        "pending_tracks": [{"title": "Pending", "artist": ""}],
        "failed_count": 1, "failed_ids": ["2"],
    }


def test_shutdown_cancels_login_before_browser_start_and_allows_restart():
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    capturer = BrowserTokenCapturer(port=12345, config=Config())
    capturer.browser_exe = "mock-browser"
    capture = capturer.capture

    def delayed_capture(**kwargs):
        started.set()
        try:
            assert release.wait(timeout=5)
            return capture(**kwargs)
        finally:
            finished.set()

    app = create_app()
    with patch("applemusic.web.runtime.BrowserTokenCapturer", return_value=capturer) as factory, \
         patch.object(capturer, "capture", side_effect=delayed_capture), \
         patch.object(capturer, "_prepare_profile_dir") as prepare, \
         patch.object(capturer, "_check_cdp_alive", return_value=False), \
         patch("applemusic.auto_token.requests.get", side_effect=OSError), \
         patch("applemusic.auto_token.subprocess.Popen") as launch:
        try:
            with TestClient(app) as api:
                api.get("/")
                assert api.post("/api/auto-login").json()["active"]
                assert started.wait(timeout=5)
                assert api.post("/api/auto-login").json()["active"]
                factory.assert_called_once()
                pool = app.state.runtime.pool
        finally:
            release.set()
        assert finished.wait(timeout=5)
        prepare.assert_not_called()
        launch.assert_not_called()
        assert capturer.get_state()["status"] == "cancelled"
        with pytest.raises(RuntimeError):
            pool.submit(lambda: None)

    with TestClient(app):
        assert app.state.runtime.pool.submit(lambda: 1).result(timeout=5) == 1
