"""Testes da Etapa 5: YouTube (trava de canal, cota diária), TikTok vault e fallbacks."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from scraper import load_queue
from tiktok_client import publish_tiktok_draft
from tiktok_token_vault import close_vault, encrypt_token_data, open_vault
from youtube_client import (
    count_youtube_uploads_today,
    is_youtube_paused,
    next_available_publish_slot,
    save_social_log,
    upload_short_to_youtube,
)


class _FakeReq:
    def __init__(self, payload):
        self._payload = payload

    def execute(self):
        return self._payload


class _FakeChannels:
    def __init__(self, channel_id):
        self._cid = channel_id

    def list(self, **kwargs):
        return _FakeReq({"items": [{"id": self._cid}]})


class _FakeVideos:
    def __init__(self, channel_id):
        self._cid = channel_id

    def insert(self, **kwargs):
        return _FakeReq({"id": "yt12345", "snippet": {"channelId": self._cid}})


class _FakeYTService:
    def __init__(self, auth_channel_id, resp_channel_id=None):
        self._auth = auth_channel_id
        self._resp = resp_channel_id or auth_channel_id

    def channels(self):
        return _FakeChannels(self._auth)

    def videos(self):
        return _FakeVideos(self._resp)


def test_youtube_channel_lock_pauses_on_mismatch(tmp_path: Path):
    course = load_queue()[0]
    video = tmp_path / "inss-1.mp4"
    video.write_bytes(b"fake-mp4")
    log_path = tmp_path / "social_log.json"
    paused_path = tmp_path / "youtube_paused.json"

    fake_yt = _FakeYTService(auth_channel_id="UC_ERRADO")
    res = upload_short_to_youtube(
        course,
        video,
        log_path=log_path,
        paused_path=paused_path,
        service=fake_yt,
        expected_channel_id="UC_CORRETO",
    )
    assert res["status"] == "paused_channel_mismatch"
    assert is_youtube_paused(paused_path)
    assert count_youtube_uploads_today(log_path) == 0


def test_youtube_upload_success_and_daily_quota(tmp_path: Path):
    course = load_queue()[0]
    video = tmp_path / "inss-1.mp4"
    video.write_bytes(b"fake-mp4")
    log_path = tmp_path / "social_log.json"
    paused_path = tmp_path / "youtube_paused.json"

    fake_yt = _FakeYTService(auth_channel_id="UC_CORRETO")
    res = upload_short_to_youtube(
        course,
        video,
        voice_variant="B",
        log_path=log_path,
        paused_path=paused_path,
        service=fake_yt,
        expected_channel_id="UC_CORRETO",
    )
    assert res["status"] == "uploaded"
    assert res["video_id"] == "yt12345"
    assert count_youtube_uploads_today(log_path) == 1

    # Slot seguinte deve ser diferente do ocupado
    slot2 = next_available_publish_slot(log_path)
    assert slot2.isoformat() != res["scheduled_for"]

    # Cancelado não conta no limite diário
    entries = [{"platform": "youtube", "uploaded_at": datetime.now(timezone.utc).isoformat(), "cancelled": True}]
    save_social_log(entries, log_path)
    assert count_youtube_uploads_today(log_path) == 0


def test_tiktok_vault_roundtrip_and_fallback(tmp_path: Path):
    enc = tmp_path / "tiktok_token.enc"
    plain = tmp_path / "tiktok_token.json"
    key = "super-secret-vault-passphrase"

    encrypt_token_data({"access_token": "tok_123"}, enc_path=enc, vault_key=key)
    assert enc.exists() and not plain.exists()

    assert open_vault(enc_path=enc, json_path=plain, vault_key=key) is True
    assert plain.exists()
    assert "tok_123" in plain.read_text(encoding="utf-8")

    assert close_vault(enc_path=enc, json_path=plain, vault_key=key) is True
    assert not plain.exists()

    # Fallback quando TIKTOK_API_DRAFTS=off
    course = load_queue()[0]
    vid = tmp_path / "sample.mp4"
    vid.write_bytes(b"mp4")
    ready = tmp_path / "tiktok_prontos"
    res = publish_tiktok_draft(course, vid, ready_dir=ready, drafts_enabled=False)
    assert res["status"] == "saved_ready"
    assert Path(res["video_path"]).exists()
    assert Path(res["caption_path"]).exists()
