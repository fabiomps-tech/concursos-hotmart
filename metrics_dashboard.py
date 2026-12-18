"""Consolidador de métricas (`data/metrics_summary.json`), incluindo teste A/B de voz."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import (
    METRICS_SUMMARY_PATH,
    SOCIAL_LOG_PATH,
    TIKTOK_VIEWS_PATH,
    VITRINE_CLICKS_PATH,
    YOUTUBE_VIEWS_PATH,
    get_max_youtube_per_day,
)
from database import Database
from youtube_client import count_youtube_uploads_today


def _read_json(path: Path | str, default: Any) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def compute_voice_ab_stats(views_data: dict[str, Any]) -> dict[str, Any]:
    """Compara views médias da Voz A (Antonio) vs Voz B (Francisca)."""
    buckets: dict[str, list[int]] = {"A": [], "B": []}
    for vid in views_data.get("videos", []):
        var = str(vid.get("voice_variant", "A")).upper()
        if var not in buckets:
            var = "A"
        buckets[var].append(int(vid.get("views", 0)))

    def _agg(vals: list[int]) -> dict[str, Any]:
        return {
            "count": len(vals),
            "total_views": sum(vals),
            "avg_views": round(sum(vals) / len(vals), 2) if vals else 0.0,
        }

    return {
        "A_antonio": _agg(buckets["A"]),
        "B_francisca": _agg(buckets["B"]),
    }


def build_metrics_summary(
    db: Database | None = None,
    *,
    views_path: Path | str = YOUTUBE_VIEWS_PATH,
    tiktok_views_path: Path | str = TIKTOK_VIEWS_PATH,
    clicks_path: Path | str = VITRINE_CLICKS_PATH,
    log_path: Path | str = SOCIAL_LOG_PATH,
    out_path: Path | str = METRICS_SUMMARY_PATH,
) -> dict[str, Any]:
    database = db or Database()
    views_data = _read_json(views_path, {"videos": []})
    tt_data = _read_json(tiktok_views_path, {"videos": [], "total_views": 0})
    clicks_data = _read_json(
        clicks_path,
        {"total_clicks": 0, "top_concursos": [], "top_areas": [], "sales": {}},
    )
    sales_raw = clicks_data.get("sales") or {}
    yt_videos = views_data.get("videos", [])
    yt_total_views = sum(int(v.get("views", 0)) for v in yt_videos)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "courses_in_vitrine": len(database.list_courses()),
        "youtube_today": count_youtube_uploads_today(log_path=log_path),
        "youtube_daily_target": get_max_youtube_per_day(),
        "youtube_total_views": yt_total_views,
        "voice_ab": compute_voice_ab_stats(views_data),
        "tiktok_views": {
            "videos_count": len(tt_data.get("videos", [])),
            "total_views": int(tt_data.get("total_views", 0)),
            "updated_at": tt_data.get("updated_at", ""),
        },
        "vitrine_clicks": {
            "total": int(clicks_data.get("total_clicks", 0)),
            "top_concursos": clicks_data.get("top_concursos", [])[:5],
            "top_areas": clicks_data.get("top_areas", [])[:5],
        },
        "hotmart_sales": {
            "approved_count": int(sales_raw.get("approved_count", 0)),
            "refunded_count": int(sales_raw.get("refunded_count", 0)),
            "total_revenue": float(sales_raw.get("total_revenue", 0.0)),
            "total_commission": float(sales_raw.get("total_commission", 0.0)),
            "conversion_rate_pct": float(sales_raw.get("conversion_rate_pct", 0.0)),
            "by_src": sales_raw.get("by_src", [])[:5],
            "by_sck": sales_raw.get("by_sck", [])[:5],
        },
        "top_telegram_searches": database.get_top_searches(limit=5),
        "last_site_build": database.get_state("last_site_build", ""),
    }

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(build_metrics_summary(), ensure_ascii=False, indent=2))
