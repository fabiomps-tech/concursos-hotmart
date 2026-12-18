"""Testes da Etapa 7: daily_report (alarme fila parada, A/B voz) e validação YAML dos workflows."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from daily_report import check_stale_queue, generate_daily_report
from database import Database
from metrics_dashboard import compute_voice_ab_stats


def test_stale_queue_alarm_triggers_when_exceeding_limit(tmp_path: Path):
    now = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    fila = tmp_path / "cursos_fila.json"
    fila.write_text(
        json.dumps(
            [
                {
                    "title": "Curso Antigo",
                    "concurso": "INSS",
                    "area": "Administrativa",
                    "hotmart_url": "https://go.hotmart.com/A1",
                    "added_at": (now - timedelta(days=8)).isoformat(),
                }
            ]
        ),
        encoding="utf-8",
    )

    status = check_stale_queue(fila, max_days=5, now_utc=now)
    assert status["stale"] is True
    assert status["age_days"] >= 8.0

    db = Database(tmp_path / "cursos.db")
    report = generate_daily_report(
        db,
        fila_path=fila,
        views_path=tmp_path / "views.json",
        paused_path=tmp_path / "paused.json",
        summary_path=tmp_path / "summary.json",
        history_path=tmp_path / "history.json",
        workflow_runs=[],
        now_utc=now,
    )
    assert "⚠️" in report["title"]
    assert any("Fila parada" in a for a in report["alerts"])
    assert (tmp_path / "history.json").exists()


def test_daily_report_all_ok_and_voice_ab_metrics(tmp_path: Path):
    now = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    fila = tmp_path / "cursos_fila.json"
    fila.write_text(
        json.dumps(
            [
                {
                    "title": "Curso Recente",
                    "concurso": "INSS",
                    "area": "Administrativa",
                    "hotmart_url": "https://go.hotmart.com/A1",
                    "added_at": (now - timedelta(hours=6)).isoformat(),
                }
            ]
        ),
        encoding="utf-8",
    )
    views_path = tmp_path / "views.json"
    views_path.write_text(
        json.dumps(
            {
                "videos": [
                    {"video_id": "v1", "voice_variant": "A", "views": 1000, "is_due": True, "is_public": True},
                    {"video_id": "v2", "voice_variant": "B", "views": 1600, "is_due": True, "is_public": True},
                ]
            }
        ),
        encoding="utf-8",
    )

    ab = compute_voice_ab_stats(json.loads(views_path.read_text(encoding="utf-8")))
    assert ab["A_antonio"]["avg_views"] == 1000.0
    assert ab["B_francisca"]["avg_views"] == 1600.0

    db = Database(tmp_path / "cursos.db")
    db.set_state("last_site_build", (now - timedelta(hours=2)).isoformat())

    report = generate_daily_report(
        db,
        fila_path=fila,
        views_path=views_path,
        paused_path=tmp_path / "no_pause.json",
        summary_path=tmp_path / "summary.json",
        history_path=tmp_path / "history.json",
        workflow_runs=[{"name": "Update Deals", "status": "completed", "conclusion": "success", "url": "https://gh"}],
        now_utc=now,
    )
    assert "✅ tudo certo" in report["title"]
    assert report["alerts"] == []


def test_all_github_workflows_are_valid_yaml():
    wf_dir = Path(__file__).resolve().parent.parent / ".github" / "workflows"
    expected = {
        "tick.yml",
        "update_deals.yml",
        "render_media.yml",
        "daily_report.yml",
        "publish_long.yml",
    }
    found = {p.name for p in wf_dir.glob("*.yml")}
    assert expected.issubset(found)

    for wf in wf_dir.glob("*.yml"):
        parsed = yaml.safe_load(wf.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
        assert "jobs" in parsed
