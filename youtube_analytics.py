"""Coleta de views do YouTube e verificação oEmbed (`200 = público`)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from config import SOCIAL_LOG_PATH, YOUTUBE_VIEWS_PATH
from youtube_client import _build_youtube_service, load_social_log

OEMBED_URL = "https://www.youtube.com/oembed"


def check_video_public_oembed(video_id: str, timeout: int = 10) -> bool:
    """Verifica via oEmbed (sem cota de API) se o vídeo está público (`HTTP 200`)."""
    if not video_id:
        return False
    try:
        resp = requests.get(
            OEMBED_URL,
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            timeout=timeout,
        )
        return resp.status_code == 200
    except Exception:
        return False


def update_youtube_views(
    *,
    log_path: Path | str = SOCIAL_LOG_PATH,
    out_path: Path | str = YOUTUBE_VIEWS_PATH,
    service: Any | None = None,
    check_oembed: bool = True,
) -> dict[str, Any]:
    """Atualiza `data/youtube_views.json` com views por vídeo e status público."""
    entries = [
        e for e in load_social_log(log_path)
        if e.get("platform") == "youtube" and not e.get("cancelled") and e.get("video_id")
    ]
    video_ids = [e["video_id"] for e in entries]
    views_map: dict[str, dict[str, Any]] = {}

    # Consulta API oficial se houver credenciais
    if video_ids:
        yt = service
        if yt is None:
            try:
                yt = _build_youtube_service()
            except Exception:
                yt = None

        if yt is not None:
            for i in range(0, len(video_ids), 50):
                batch = video_ids[i : i + 50]
                resp = yt.videos().list(part="statistics,status", id=",".join(batch)).execute()
                for item in resp.get("items", []):
                    vid = item["id"]
                    stats = item.get("statistics", {})
                    views_map[vid] = {
                        "views": int(stats.get("viewCount", 0)),
                        "likes": int(stats.get("likeCount", 0)),
                        "comments": int(stats.get("commentCount", 0)),
                        "privacy": item.get("status", {}).get("privacyStatus", ""),
                    }

    now = datetime.now(timezone.utc)
    records: list[dict[str, Any]] = []
    for e in entries:
        vid = e["video_id"]
        stats = views_map.get(vid, {"views": 0, "likes": 0, "comments": 0, "privacy": ""})
        sched_str = e.get("scheduled_for", "")
        is_due = False
        if sched_str:
            try:
                sched_dt = datetime.fromisoformat(sched_str.replace("Z", "+00:00")).astimezone(timezone.utc)
                is_due = sched_dt <= now
            except ValueError:
                is_due = False

        is_public = check_video_public_oembed(vid) if (check_oembed and is_due) else (stats.get("privacy") == "public")
        records.append(
            {
                "course_id": e.get("course_id", ""),
                "curso_num": e.get("curso_num"),
                "video_id": vid,
                "voice_variant": e.get("voice_variant", "A"),
                "scheduled_for": sched_str,
                "is_due": is_due,
                "is_public": is_public,
                **stats,
            }
        )

    payload = {
        "updated_at": now.isoformat(),
        "videos": records,
    }
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(update_youtube_views(), ensure_ascii=False, indent=2))
