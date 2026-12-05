from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
import threading
import time
import wave

import av
import numpy as np
import pytest
from mutagen.mp4 import MP4, MP4Cover
from PIL import Image

from applemusic.extractors import bilibili_downloader as bili
from applemusic.extractors import local_manager


def _make_wav(path: Path, rate: int = 44100, channels: int = 2, duration_sec: float = 0.5) -> Path:
    n_samples = int(rate * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * (n_samples * channels))
    return path


def _make_aac_m4a(
    path: Path,
    fmt: str = "ipod",
    options: dict = None,
    rate: int = 44100,
    layout: str = "stereo",
    duration_sec: float = 0.6,
) -> Path:
    channels = 2 if layout == "stereo" else 1
    n_samples = int(rate * duration_sec)
    t = np.arange(n_samples, dtype=np.float32) / rate
    tone = (0.1 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
    pcm = np.tile(tone, (channels, 1))
    open_kwargs = {"mode": "w", "format": fmt}
    if options:
        open_kwargs["options"] = options
    with av.open(str(path), **open_kwargs) as oc:
        stream = oc.add_stream("aac", rate=rate, layout=layout)
        stream.bit_rate = 192000
        for i in range(0, n_samples, 1024):
            chunk = np.ascontiguousarray(pcm[:, i:i + 1024])
            frame = av.AudioFrame.from_ndarray(chunk, format="fltp", layout=layout)
            frame.sample_rate = rate
            for pkt in stream.encode(frame):
                oc.mux(pkt)
        for pkt in stream.encode():
            oc.mux(pkt)
    return path


def _make_image_bytes(fmt: str) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color=(120, 60, 200)).save(buf, format=fmt)
    return buf.getvalue()


def _http_response(payload=None, content: bytes = b"", status_code: int = 200, headers: dict = None):
    resp = Mock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.content = content
    resp.json.return_value = payload
    resp.raise_for_status = Mock()
    return resp


@pytest.fixture(autouse=True)
def _fast_verify(monkeypatch):
    monkeypatch.setattr(bili, "AUTO_IMPORT_VERIFY_TIMEOUT", 0.05)
    monkeypatch.setattr(bili, "AUTO_IMPORT_POLL_INTERVAL", 0.01)


@pytest.fixture
def isolated_dirs(monkeypatch, tmp_path):
    backup = tmp_path / "backup"
    auto = tmp_path / "auto"
    am_lib = tmp_path / "am_media"
    backup.mkdir()
    auto.mkdir()
    am_lib.mkdir()
    monkeypatch.setattr(bili, "get_backup_download_dir", lambda: str(backup))
    monkeypatch.setattr(bili, "get_apple_music_auto_add_dir", lambda: str(auto))
    monkeypatch.setattr(local_manager, "get_apple_music_auto_add_dir", lambda: str(auto))
    monkeypatch.setattr(local_manager, "get_apple_music_library_media_dir", lambda: str(am_lib))
    return backup, auto, am_lib


# ---------------------------------------------------------------------------
# 1. Container & AAC-LC compliance
# ---------------------------------------------------------------------------

def test_extract_produces_apple_m4a_faststart_aac_lc_stereo(tmp_path):
    src = _make_wav(tmp_path / "mono_22k.wav", rate=22050, channels=1, duration_sec=0.5)
    out = tmp_path / "out.m4a"
    bili.extract_audio_from_video(str(src), str(out))

    ok, reason = bili.validate_apple_music_m4a(str(out))
    assert ok, reason
    box_info = bili.inspect_m4a_container(str(out))
    assert box_info["major_brand"] == "M4A "
    assert box_info["moov_before_mdat"] is True

    audio_info = bili.inspect_audio(str(out), full_decode=True)
    assert audio_info["codec"] == "aac"
    assert audio_info["profile"].upper() == "LC"
    assert audio_info["sbr"] is False
    assert audio_info["channels"] == 2
    assert audio_info["sample_rate"] == 44100


def test_validate_rejects_legacy_isom_and_moov_after_mdat(tmp_path):
    legacy = _make_aac_m4a(tmp_path / "legacy.m4a", fmt="mp4", options=None)
    box_info = bili.inspect_m4a_container(str(legacy))
    assert box_info["major_brand"] == "isom"
    assert box_info["moov_before_mdat"] is False

    ok, reason = bili.validate_apple_music_m4a(str(legacy))
    assert not ok
    assert "M4A" in reason or "faststart" in reason


def test_validate_rejects_he_aac_and_sbr(monkeypatch, tmp_path):
    compliant = _make_aac_m4a(
        tmp_path / "base.m4a", fmt="ipod", options={"movflags": "+faststart"}
    )
    monkeypatch.setattr(
        bili,
        "inspect_audio",
        lambda path, full_decode=True: {
            "ok": True,
            "reason": "",
            "codec": "aac",
            "profile": "HE-AAC",
            "sample_rate": 44100,
            "channels": 2,
            "declared_duration": 1.0,
            "decoded_duration": 1.0,
            "max_frame_samples": 2048,
            "sbr": True,
        },
    )
    assert not bili._can_remux_losslessly(str(compliant))
    ok, reason = bili.validate_apple_music_m4a(str(compliant))
    assert not ok
    assert "AAC-LC" in reason


def test_he_aac_source_is_transcoded_not_remuxed(monkeypatch, tmp_path):
    src = _make_aac_m4a(
        tmp_path / "src.m4a", fmt="ipod", options={"movflags": "+faststart"}
    )
    out = tmp_path / "transcoded.m4a"
    # Pretend source is HE-AAC so lossless remux is disallowed and transcode branch runs.
    monkeypatch.setattr(bili, "_can_remux_losslessly", lambda path: False)
    bili.extract_audio_from_video(str(src), str(out))

    ok, reason = bili.validate_apple_music_m4a(str(out))
    assert ok, reason


# ---------------------------------------------------------------------------
# 2. Truncation / Content-Length & cache self-healing
# ---------------------------------------------------------------------------

def test_truncated_m4a_is_rejected(tmp_path):
    good = _make_aac_m4a(
        tmp_path / "good.m4a",
        fmt="ipod",
        options={"movflags": "+faststart"},
        duration_sec=3.0,
    )
    raw = good.read_bytes()
    truncated = tmp_path / "truncated.m4a"
    # Cut the mdat payload in half while preserving moov duration header
    truncated.write_bytes(raw[: len(raw) // 2])

    assert not bili._is_readable_audio(str(truncated))
    ok, _ = bili.validate_apple_music_m4a(str(truncated))
    assert not ok


def test_download_stream_verifies_content_length(monkeypatch, tmp_path):
    bad_resp = Mock()
    bad_resp.headers = {"Content-Length": "100"}
    bad_resp.iter_content.return_value = [b"short"]
    bad_resp.raise_for_status = Mock()
    monkeypatch.setattr(bili._client.session, "get", Mock(return_value=bad_resp))

    dest = tmp_path / "partial.m4a"
    with pytest.raises(RuntimeError, match="不完整"):
        bili._download_stream_to_file("https://mock/audio", str(dest), max_attempts=2)
    assert not dest.exists()


def test_legacy_isom_cache_self_heals_in_place_on_reuse(monkeypatch, isolated_dirs, tmp_path):
    backup, auto, _ = isolated_dirs
    cached = backup / "miu-clips - 絆 [BV1os411e7jq].m4a"
    _make_aac_m4a(cached, fmt="mp4", options=None, duration_sec=0.5)
    assert not bili.validate_apple_music_m4a(str(cached))[0]

    getter = Mock(side_effect=AssertionError("should not re-download intact legacy cache"))
    monkeypatch.setattr(bili._client.session, "get", getter)

    res = bili.download_bilibili_audio("BV1os411e7jq", "絆", "miu-clips")
    assert res["success"] is True
    assert res["reused"] is True
    assert res["auto_imported"] is True
    assert bili.validate_apple_music_m4a(str(cached))[0]


def test_corrupt_cache_triggers_redownload_and_replaces_cache(monkeypatch, isolated_dirs, tmp_path):
    backup, auto, _ = isolated_dirs
    cached = backup / "miu-clips - 絆 [BV1os411e7jq].m4a"
    cached.write_bytes(b"corrupt" * 500)

    source_m4a = _make_aac_m4a(
        tmp_path / "source.m4a", fmt="ipod", options={"movflags": "+faststart"}
    )
    source_bytes = source_m4a.read_bytes()

    def fake_get(url, **kwargs):
        if url.endswith("/view"):
            return _http_response({"code": 0, "data": {"cid": 123, "pic": ""}})
        if url.endswith("/playurl"):
            return _http_response({"data": {"dash": {"audio": [{"baseUrl": "https://mock/stream"}]}}})
        stream_resp = Mock()
        stream_resp.headers = {"Content-Length": str(len(source_bytes))}
        stream_resp.iter_content.return_value = [source_bytes]
        stream_resp.raise_for_status = Mock()
        return stream_resp

    monkeypatch.setattr(bili._client.session, "get", Mock(side_effect=fake_get))
    res = bili.download_bilibili_audio("BV1os411e7jq", "絆", "miu-clips")

    assert res["success"] is True
    assert not res.get("reused")
    assert bili.validate_apple_music_m4a(str(cached))[0]


# ---------------------------------------------------------------------------
# 3. Cover sniffing & MP4 metadata
# ---------------------------------------------------------------------------

def test_prepare_mp4_cover_formats():
    png_covr = bili.prepare_mp4_cover(_make_image_bytes("PNG"))
    assert png_covr is not None and png_covr.imageformat == MP4Cover.FORMAT_PNG

    jpg_covr = bili.prepare_mp4_cover(_make_image_bytes("JPEG"))
    assert jpg_covr is not None and jpg_covr.imageformat == MP4Cover.FORMAT_JPEG

    webp_covr = bili.prepare_mp4_cover(_make_image_bytes("WEBP"))
    assert webp_covr is not None and webp_covr.imageformat == MP4Cover.FORMAT_JPEG
    assert bytes(webp_covr).startswith(b"\xff\xd8\xff")

    assert bili.prepare_mp4_cover(b"not-an-image") is None


def test_download_writes_tags_including_aart_and_webp_cover(monkeypatch, isolated_dirs, tmp_path):
    backup, auto, _ = isolated_dirs
    source_m4a = _make_aac_m4a(
        tmp_path / "source.m4a", fmt="ipod", options={"movflags": "+faststart"}
    )
    source_bytes = source_m4a.read_bytes()
    webp_bytes = _make_image_bytes("WEBP")

    def fake_get(url, **kwargs):
        if url.endswith("/view"):
            return _http_response({"code": 0, "data": {"cid": 123, "pic": "https://mock/cover.webp"}})
        if url.endswith("/playurl"):
            return _http_response({"data": {"dash": {"audio": [{"baseUrl": "https://mock/stream"}]}}})
        if url == "https://mock/cover.webp":
            return _http_response(content=webp_bytes, status_code=200)
        stream_resp = Mock()
        stream_resp.headers = {"Content-Length": str(len(source_bytes))}
        stream_resp.iter_content.return_value = [source_bytes]
        stream_resp.raise_for_status = Mock()
        return stream_resp

    monkeypatch.setattr(bili._client.session, "get", Mock(side_effect=fake_get))
    res = bili.download_bilibili_audio(
        "BV1os411e7jq", "絆", "miu-clips", target_album="Rhythm of My Heart"
    )
    assert res["success"] is True

    tags = MP4(res["local_path"]).tags
    assert tags["\xa9nam"] == ["絆"]
    assert tags["\xa9ART"] == ["miu-clips"]
    assert tags["aART"] == ["miu-clips"]
    assert tags["\xa9alb"] == ["Rhythm of My Heart"]
    assert tags["covr"][0].imageformat == MP4Cover.FORMAT_JPEG


# ---------------------------------------------------------------------------
# 4. Import verification (Not Added detection) & local_manager
# ---------------------------------------------------------------------------

def test_publish_detects_apple_music_not_added_rejection(isolated_dirs, tmp_path):
    _, auto, _ = isolated_dirs
    src = _make_aac_m4a(
        tmp_path / "miu-clips - 絆.m4a", fmt="ipod", options={"movflags": "+faststart"}
    )

    # Simulate Apple Music rejecting the file into "Not Added/<ts>/miu-clips - 絆.m4a"
    def simulate_am_reject():
        dest = auto / "miu-clips - 絆.m4a"
        for _ in range(30):
            if dest.exists():
                rejected_dir = auto / "Not Added" / "2026-12-05"
                rejected_dir.mkdir(parents=True, exist_ok=True)
                dest.replace(rejected_dir / "miu-clips - 絆.m4a")
                return
            time.sleep(0.005)

    t = threading.Thread(target=simulate_am_reject, daemon=True)
    t.start()
    pub = bili.publish_to_apple_music(str(src), "miu-clips - 絆.m4a", str(auto), verify_timeout=0.5)
    t.join(timeout=1.0)

    assert pub["auto_imported"] is False
    assert pub["status"] == "rejected"
    assert "Not Added" in pub["error"]


def test_local_manager_import_normalizes_legacy_m4a_and_rejects_corrupt(isolated_dirs, tmp_path):
    _, auto, _ = isolated_dirs
    legacy = _make_aac_m4a(tmp_path / "legacy_track.m4a", fmt="mp4", options=None)
    corrupt = tmp_path / "corrupt_track.m4a"
    corrupt.write_bytes(b"corrupt" * 100)

    ok_cnt, failed = local_manager.import_local_tracks_to_applemusic([str(legacy), str(corrupt)])
    assert ok_cnt == 1
    assert failed == [str(corrupt)]

    imported_file = auto / "legacy_track.m4a"
    assert imported_file.exists()
    assert bili.validate_apple_music_m4a(str(imported_file))[0]


# ---------------------------------------------------------------------------
# 5. Short title exact matching (e.g. 《絆》)
# ---------------------------------------------------------------------------

def test_find_existing_short_title_no_false_substring_match(isolated_dirs):
    backup, _, am_lib = isolated_dirs
    unrelated = _make_aac_m4a(
        backup / "Other Artist - 絆の奇跡 [BV1111111111].m4a",
        fmt="ipod",
        options={"movflags": "+faststart"},
    )
    assert unrelated.exists()
    # Must NOT match "絆の奇跡" when searching for 《絆》
    assert bili.find_existing_bilibili_audio("絆", "miu-clips") is None

    exact = _make_aac_m4a(
        backup / "miu-clips - 絆 [BV1os411e7jq].m4a",
        fmt="ipod",
        options={"movflags": "+faststart"},
    )
    assert bili.find_existing_bilibili_audio("絆", "miu-clips") == str(exact)

    # Also verify Apple Music library folder layout ("Artist/Album/01 Title.m4a")
    am_track_dir = am_lib / "miu-clips" / "Rhythm of My Heart"
    am_track_dir.mkdir(parents=True)
    am_track = _make_aac_m4a(
        am_track_dir / "01 絆.m4a", fmt="ipod", options={"movflags": "+faststart"}
    )
    assert bili.find_existing_bilibili_audio("絆", "miu-clips") == str(am_track)
