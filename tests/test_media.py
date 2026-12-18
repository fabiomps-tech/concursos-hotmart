"""Testes da Etapa 4: media_generator (paletas, ease_pop_in, vídeo 9:16 e retenção)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2

from media_generator import (
    FPS,
    HEIGHT,
    WIDTH,
    ease_pop_in,
    generate_short_video,
    get_palette,
    prune_media_directory,
)
from scraper import load_queue


def test_palette_and_ease_pop_in():
    assert get_palette("Policial") != get_palette("Fiscal & Controle")
    assert abs(ease_pop_in(0.0)) < 0.01
    assert abs(ease_pop_in(1.0) - 1.0) < 0.01
    assert ease_pop_in(0.6) > 1.0  # overshoot estilo CapCut


def test_generate_short_video_offline_mock_creates_valid_9x16_mp4(tmp_path: Path):
    course = load_queue()[0]
    res = generate_short_video(
        course,
        output_dir=tmp_path,
        voice_ab=True,
        offline_mock=True,
    )
    video_path = Path(res["video_path"])
    caption_path = Path(res["caption_path"])
    card_path = Path(res["card_path"])

    assert video_path.exists() and video_path.stat().st_size > 10_000
    assert caption_path.exists()
    assert card_path.exists()
    assert "vitrine" in caption_path.read_text(encoding="utf-8").lower()

    cap = cv2.VideoCapture(str(video_path))
    try:
        assert cap.isOpened()
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        assert (w, h) == (WIDTH, HEIGHT)
        assert abs(fps - FPS) < 1.0
    finally:
        cap.release()


def test_prune_media_directory_removes_old_files(tmp_path: Path):
    old_file = tmp_path / "old.mp4"
    new_file = tmp_path / "new.mp4"
    old_file.write_bytes(b"12345")
    new_file.write_bytes(b"67890")

    old_ts = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    (tmp_path / "_index.json").write_text(json.dumps({"old.mp4": old_ts}), encoding="utf-8")

    res = prune_media_directory(tmp_path, retention_days=3, max_file_mb=90.0)
    assert "old.mp4" in res["removed"]
    assert not old_file.exists()
    assert new_file.exists()
    assert res["kept"] == 1
