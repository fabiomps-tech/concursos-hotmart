"""Coleta estatísticas agregadas de cliques do Cloudflare Worker (`GET /stats`)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from config import VITRINE_CLICKS_PATH, get_click_tracker_token, get_click_tracker_url


def fetch_vitrine_clicks(
    *,
    tracker_url: str | None = None,
    token: str | None = None,
    out_path: Path | str = VITRINE_CLICKS_PATH,
) -> dict[str, Any]:
    url = (tracker_url if tracker_url is not None else get_click_tracker_url()).strip().rstrip("/")
    tok = (token if token is not None else get_click_tracker_token()).strip()
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    if not (url and tok):
        empty = {
            "total_clicks": 0,
            "by_slug": {},
            "top_courses": [],
            "top_concursos": [],
            "top_areas": [],
            "by_day": {},
            "status": "not_configured",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        target.write_text(json.dumps(empty, ensure_ascii=False, indent=2), encoding="utf-8")
        return empty

    resp = requests.get(
        f"{url}/stats",
        headers={"Authorization": f"Bearer {tok}"},
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    data["fetched_at"] = datetime.now(timezone.utc).isoformat()
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


if __name__ == "__main__":
    print(json.dumps(fetch_vitrine_clicks(), ensure_ascii=False, indent=2))
