"""Cliente oficial Instagram Reels (Graph API Business) com limite diário e fallback."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from config import (
    BRT,
    OUTPUT_DIR,
    SOCIAL_LOG_PATH,
    get_ig_access_token,
    get_ig_user_id,
    get_max_instagram_per_day,
)
from copywriter import build_social_caption
from youtube_client import load_social_log, save_social_log

IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"


def count_instagram_posts_today(
    log_path: Path | str = SOCIAL_LOG_PATH,
    now_brt: datetime | None = None,
) -> int:
    now = now_brt or datetime.now(BRT)
    today_str = now.strftime("%Y-%m-%d")
    count = 0
    for item in load_social_log(log_path):
        if item.get("platform") != "instagram" or item.get("cancelled"):
            continue
        ts = item.get("uploaded_at") or ""
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(BRT)
            if dt.strftime("%Y-%m-%d") == today_str:
                count += 1
        except ValueError:
            continue
    return count


def save_instagram_ready_bundle(
    course: dict[str, Any],
    video_path: Path | str,
    ready_dir: Path | str | None = None,
) -> dict[str, Any]:
    target_dir = Path(ready_dir) if ready_dir else (OUTPUT_DIR / "instagram_prontos")
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = course["slug"]
    dst_video = target_dir / f"{slug}.mp4"
    dst_txt = target_dir / f"{slug}.txt"
    shutil.copy2(video_path, dst_video)
    dst_txt.write_text(build_social_caption(course, platform="instagram"), encoding="utf-8")
    return {
        "status": "saved_ready",
        "platform": "instagram",
        "video_path": str(dst_video),
        "caption_path": str(dst_txt),
    }


def publish_reel_to_instagram(
    course: dict[str, Any],
    video_path: Path | str,
    *,
    public_video_url: str = "",
    log_path: Path | str = SOCIAL_LOG_PATH,
    ready_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Publica Reel via Graph API se houver credencial + URL pública e cota; senão salva pronto."""
    token = get_ig_access_token()
    user_id = get_ig_user_id()
    if not (token and user_id and public_video_url):
        return save_instagram_ready_bundle(course, video_path, ready_dir=ready_dir)

    if count_instagram_posts_today(log_path=log_path) >= get_max_instagram_per_day():
        res = save_instagram_ready_bundle(course, video_path, ready_dir=ready_dir)
        res["fallback_reason"] = "quota_reached"
        return res

    caption = build_social_caption(course, platform="instagram")
    create_resp = requests.post(
        f"{IG_GRAPH_BASE}/{user_id}/media",
        data={
            "media_type": "REELS",
            "video_url": public_video_url,
            "caption": caption,
            "access_token": token,
        },
        timeout=30,
    )
    if create_resp.status_code >= 400:
        res = save_instagram_ready_bundle(course, video_path, ready_dir=ready_dir)
        res["fallback_reason"] = f"create_http_{create_resp.status_code}"
        return res

    creation_id = create_resp.json().get("id", "")
    pub_resp = requests.post(
        f"{IG_GRAPH_BASE}/{user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=30,
    )
    if pub_resp.status_code >= 400:
        res = save_instagram_ready_bundle(course, video_path, ready_dir=ready_dir)
        res["fallback_reason"] = f"publish_http_{pub_resp.status_code}"
        return res

    media_id = pub_resp.json().get("id", "")
    entry = {
        "course_id": course["course_id"],
        "curso_num": int(course["curso_num"]),
        "platform": "instagram",
        "media_id": media_id,
        "uploaded_at": datetime.now(BRT).isoformat(),
        "cancelled": False,
    }
    entries = load_social_log(log_path)
    entries.append(entry)
    save_social_log(entries, log_path)
    return {"status": "published", **entry}
