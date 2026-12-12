"""Regression coverage for the Web playlist input endpoints."""

import pytest
from fastapi.testclient import TestClient

from applemusic.web.app import SESSION_API_TOKEN, app


@pytest.fixture
def client():
    with TestClient(app, headers={"X-App-Token": SESSION_API_TOKEN}) as test_client:
        yield test_client


def test_parse_playlist_accepts_legacy_url_field_and_includes_cover(client, tmp_path):
    playlist_file = tmp_path / "试听.txt"
    playlist_file.write_text("晴天 - 周杰伦\n", encoding="utf-8")

    response = client.post("/api/parse", json={"url": str(playlist_file)})

    assert response.status_code == 200
    result = response.json()
    assert result["success"] is True
    assert result["name"] == "试听"
    assert result["cover_url"] is None
    assert result["tracks"][0]["title"] == "晴天"
    assert result["playlist"] == {k: v for k, v in result.items() if k not in ("success", "playlist")}


def test_parse_text_accepts_legacy_custom_text_field(client):
    response = client.post("/api/parse-text", json={
        "custom_text": "# 备注\n\n晴天 - 周杰伦 / 客席\n无歌手曲目",
        "playlist_name": "粘贴歌单",
    })

    assert response.status_code == 200
    result = response.json()
    assert result["name"] == "粘贴歌单"
    assert result["source"] == "文本粘贴"
    assert result["track_count"] == 2
    assert "cover_url" not in result
    assert [track["artists"] for track in result["tracks"]] == [["周杰伦", "客席"], []]
    assert result["playlist"]["tracks"] == result["tracks"]


@pytest.mark.parametrize(("filename", "content", "track_source"), [
    ("歌单.TXT", "晴天 - 周杰伦", "local_txt"),
    ("歌单.csv", "title,artist\n晴天,周杰伦", "local_csv"),
])
def test_upload_text_or_csv_playlist(client, filename, content, track_source):
    response = client.post("/api/upload-file", json={"filename": filename, "content": content})

    assert response.status_code == 200
    result = response.json()
    assert result["success"] is True
    assert result["name"] == "歌单"
    assert result["description"] == f"从文件 {filename} 上传导入"
    assert result["source"] == "本地文件"
    assert result["track_count"] == 1
    assert result["tracks"][0]["artists"] == ["周杰伦"]
    assert result["tracks"][0]["source"] == track_source
    assert "cover_url" not in result
    assert result["playlist"]["name"] == result["name"]


@pytest.mark.parametrize(("path", "payload", "detail"), [
    ("/api/parse", {}, "请输入歌单链接或内容"),
    ("/api/parse-text", {"text": "# 备注"}, "未解析到有效歌曲行，格式如：晴天 - 周杰伦"),
    ("/api/upload-file", {"filename": "wrong.json", "content": ""}, "仅支持上传 .txt 或 .csv 格式歌单文件"),
])
def test_ingestion_validation_errors(client, path, payload, detail):
    response = client.post(path, json=payload)

    assert response.status_code == 400
    assert response.json() == {"detail": detail}
