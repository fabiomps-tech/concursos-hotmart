"""Cliente oficial TikTok (rascunhos na caixa de entrada) com fallback para pasta pronta.

Respeita o limite de 5 rascunhos pendentes (`spam_risk_too_many_pending_share`).
Quando cheio, sem token ou com `TIKTOK_API_DRAFTS=off`, copia `.mp4` e `.txt`
para `output/tiktok_prontos/` (que vai para a branch órfã `media`).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import requests

from config import OUTPUT_DIR, TIKTOK_TOKEN_JSON_PATH, is_tiktok_drafts_enabled
from copywriter import build_tiktok_caption, validate_tiktok_caption

TIKTOK_INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"


def save_tiktok_ready_bundle(
    course: dict[str, Any],
    video_path: Path | str,
    ready_dir: Path | str | None = None,
    *,
    post_mode: str = "commercial",
) -> dict[str, Any]:
    """Salva `.mp4` + `.txt` orgânico validado para postagem em `output/tiktok_prontos/`."""
    target_dir = Path(ready_dir) if ready_dir else (OUTPUT_DIR / "tiktok_prontos")
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = course["slug"]
    dst_video = target_dir / f"{slug}.mp4"
    dst_txt = target_dir / f"{slug}.txt"

    caption = build_tiktok_caption(course, post_mode=post_mode)
    violations = validate_tiktok_caption(caption)
    if violations:
        raise ValueError(f"Legenda TikTok reprovada antes da exportação: {violations}")

    src_video = Path(video_path).resolve()
    if src_video != dst_video.resolve():
        shutil.copy2(src_video, dst_video)
    dst_txt.write_text(caption, encoding="utf-8")
    return {
        "status": "saved_ready",
        "platform": "tiktok",
        "post_mode": post_mode,
        "video_path": str(dst_video),
        "caption_path": str(dst_txt),
    }


def publish_tiktok_draft(
    course: dict[str, Any],
    video_path: Path | str,
    *,
    token_path: Path | str = TIKTOK_TOKEN_JSON_PATH,
    ready_dir: Path | str | None = None,
    drafts_enabled: bool | None = None,
    post_mode: str = "commercial",
) -> dict[str, Any]:
    """Envia rascunho para a caixa de entrada do TikTok via API oficial ou salva em pasta pronta."""
    enabled = is_tiktok_drafts_enabled() if drafts_enabled is None else drafts_enabled
    tok_file = Path(token_path)
    if not enabled or not tok_file.exists():
        return save_tiktok_ready_bundle(course, video_path, ready_dir=ready_dir, post_mode=post_mode)

    try:
        token_data = json.loads(tok_file.read_text(encoding="utf-8"))
        access_token = str(token_data.get("access_token", "")).strip()
    except Exception:
        access_token = ""

    if not access_token:
        return save_tiktok_ready_bundle(course, video_path, ready_dir=ready_dir)

    vpath = Path(video_path)
    size = vpath.stat().st_size
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    payload = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": size,
            "total_chunk_count": 1,
        }
    }

    resp = requests.post(TIKTOK_INBOX_INIT_URL, headers=headers, json=payload, timeout=30)
    data = resp.json() if resp.content else {}
    err_code = data.get("error", {}).get("code", "")

    if err_code == "spam_risk_too_many_pending_share" or resp.status_code >= 400:
        fallback = save_tiktok_ready_bundle(course, video_path, ready_dir=ready_dir)
        fallback["fallback_reason"] = err_code or f"http_{resp.status_code}"
        return fallback

    upload_url = data.get("data", {}).get("upload_url", "")
    publish_id = data.get("data", {}).get("publish_id", "")
    if not upload_url:
        fallback = save_tiktok_ready_bundle(course, video_path, ready_dir=ready_dir)
        fallback["fallback_reason"] = "missing_upload_url"
        return fallback

    up_resp = requests.put(
        upload_url,
        headers={
            "Content-Type": "video/mp4",
            "Content-Range": f"bytes 0-{size - 1}/{size}",
        },
        data=vpath.read_bytes(),
        timeout=120,
    )
    if up_resp.status_code >= 400:
        fallback = save_tiktok_ready_bundle(course, video_path, ready_dir=ready_dir)
        fallback["fallback_reason"] = f"upload_http_{up_resp.status_code}"
        return fallback

    return {
        "status": "draft_uploaded",
        "platform": "tiktok",
        "publish_id": publish_id,
    }
