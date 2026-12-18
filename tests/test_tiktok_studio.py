"""Testes unitários para browser_local, tiktok_studio e auto_tiktok_studio."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from browser_local import get_profile_dir
from config import BRT
from tiktok_studio import (
    MAX_FILE_SIZE_BYTES,
    list_eligible_videos,
    load_log,
    next_free_slots,
    registrar,
)


def test_profile_dir_is_in_localappdata_and_outside_repo(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("TIKTOK_CHROME_PROFILE", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    prof = get_profile_dir()
    assert prof.exists()
    assert str(tmp_path) in str(prof)


def test_list_eligible_videos_filters_registered_oversize_and_old(tmp_path: Path):
    prontos = tmp_path / "tiktok_prontos"
    prontos.mkdir()
    log_path = tmp_path / "tiktok_studio_log.json"
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    # 1. Elegível
    v_ok = prontos / "inss-1.mp4"
    v_ok.write_bytes(b"0" * 50_000)
    (prontos / "inss-1.txt").write_text("Legenda INSS #publi", encoding="utf-8")

    # 2. Já registrado
    v_done = prontos / "pf-2.mp4"
    v_done.write_bytes(b"0" * 50_000)
    (prontos / "pf-2.txt").write_text("Legenda PF #publi", encoding="utf-8")
    registrar("pf-2", datetime(2026, 12, 18, 13, 30, tzinfo=BRT), log_path=log_path)

    # 3. Maior que 3.7 MB
    v_big = prontos / "big-3.mp4"
    v_big.write_bytes(b"0" * (MAX_FILE_SIZE_BYTES + 100))
    (prontos / "big-3.txt").write_text("Legenda grande", encoding="utf-8")

    # 4. Mais antigo que 24h
    v_old = prontos / "old-4.mp4"
    v_old.write_bytes(b"0" * 50_000)
    (prontos / "old-4.txt").write_text("Legenda antiga", encoding="utf-8")
    old_ts = (now - timedelta(hours=30)).timestamp()
    os.utime(v_old, (old_ts, old_ts))

    # Ajusta mtime dos demais para `now`
    now_ts = now.timestamp()
    for p in (v_ok, v_done, v_big):
        os.utime(p, (now_ts, now_ts))

    eligible = list_eligible_videos(prontos, log_path=log_path, now_utc=now)
    assert [e["slug"] for e in eligible] == ["inss-1"]


def test_next_free_slots_respects_24h_interval_and_30min_lead(tmp_path: Path):
    log_path = tmp_path / "tiktok_studio_log.json"
    # 11:10 BRT -> 11:30 está a apenas 20 min (<30 min), então o 1º slot elegível é 13:30
    now_brt = datetime(2026, 12, 18, 11, 10, tzinfo=BRT)
    # Marca 13:30 de hoje como já ocupado -> próximo slot precisa respeitar >= 24h (amanhã >= 13:30)
    registrar("ja-foi", datetime(2026, 12, 18, 13, 30, tzinfo=BRT), log_path=log_path)

    slots = next_free_slots(2, log_path=log_path, now_brt=now_brt)
    assert [s.strftime("%Y-%m-%d %H:%M") for s in slots] == [
        "2026-12-19 13:30",
        "2026-12-20 13:30",
    ]
    assert len(load_log(log_path)) == 1
