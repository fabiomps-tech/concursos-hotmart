"""Testes unitários para vendas Hotmart (webhook), views TikTok e relatório diário sem IA."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from auto_tiktok_studio import parse_compact_count
from daily_report import generate_daily_report
from database import Database
from metrics_dashboard import build_metrics_summary


def test_parse_compact_count():
    assert parse_compact_count("420") == 420
    assert parse_compact_count("1,2 mil") == 1200
    assert parse_compact_count("3.5K") == 3500
    assert parse_compact_count("1,5 mi") == 1_500_000
    assert parse_compact_count("") == 0


def test_metrics_summary_and_daily_report_include_sales_and_views(tmp_path: Path):
    db = Database(tmp_path / "cursos.db")
    views_yt = tmp_path / "youtube_views.json"
    views_tt = tmp_path / "tiktok_views.json"
    clicks = tmp_path / "vitrine_clicks.json"
    summary_path = tmp_path / "metrics_summary.json"

    views_yt.write_text(
        json.dumps({"videos": [{"video_id": "v1", "voice_variant": "A", "views": 850, "is_due": True, "is_public": True}]}),
        encoding="utf-8",
    )
    views_tt.write_text(
        json.dumps({"total_views": 1400, "videos": [{"title": "INSS", "views": 1400}]}),
        encoding="utf-8",
    )
    clicks.write_text(
        json.dumps(
            {
                "total_clicks": 50,
                "top_concursos": [{"name": "INSS", "clicks": 50}],
                "top_areas": [{"name": "Administrativa", "clicks": 50}],
                "sales": {
                    "approved_count": 2,
                    "refunded_count": 0,
                    "total_revenue": 594.0,
                    "total_commission": 237.6,
                    "conversion_rate_pct": 4.0,
                    "by_src": [{"src": "vitrine", "sales": 2, "revenue": 594.0, "commission": 237.6}],
                    "by_sck": [{"sck": "curso_1", "sales": 2, "revenue": 594.0, "commission": 237.6}],
                },
            }
        ),
        encoding="utf-8",
    )

    summary = build_metrics_summary(
        db,
        views_path=views_yt,
        tiktok_views_path=views_tt,
        clicks_path=clicks,
        log_path=tmp_path / "social_log.json",
        out_path=summary_path,
    )
    assert summary["youtube_total_views"] == 850
    assert summary["tiktok_views"]["total_views"] == 1400
    assert summary["hotmart_sales"]["approved_count"] == 2
    assert summary["hotmart_sales"]["total_commission"] == 237.6
    assert summary["hotmart_sales"]["conversion_rate_pct"] == 4.0

    # Verifica também que worker.js expõe o endpoint /hotmart-webhook
    worker_src = (Path(__file__).resolve().parent.parent / "workers" / "click-tracker" / "worker.js").read_text(
        encoding="utf-8"
    )
    assert "/hotmart-webhook" in worker_src
    assert "X-HOTMART-HOTTOK" in worker_src

    # Relatório diário renderiza as seções sem IA
    fila = tmp_path / "fila.json"
    now = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    fila.write_text(
        json.dumps([{"title": "INSS", "concurso": "INSS", "area": "Administrativa", "hotmart_url": "https://go.hotmart.com/A1", "added_at": now.isoformat()}]),
        encoding="utf-8",
    )
    report = generate_daily_report(
        db,
        fila_path=fila,
        views_path=views_yt,
        paused_path=tmp_path / "paused.json",
        summary_path=summary_path,
        history_path=tmp_path / "history.json",
        workflow_runs=[],
        now_utc=now,
    )
    assert "Compras & Conversão Hotmart" in report["body"]
    assert "Visualizações (YouTube + TikTok" in report["body"]
