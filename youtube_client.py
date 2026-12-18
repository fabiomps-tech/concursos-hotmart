"""Cliente oficial YouTube Data API v3 para publicação de Shorts agendados.

Regras e travas obrigatórias:
- `privacyStatus="private"` + `publishAt` nos 6 horários de pico BRT:
  `11:30, 13:30, 16:30, 18:30, 20:00, 21:30`.
- Limite diário real (`MAX_YOUTUBE_PER_DAY=6`): conta em `data/social_log.json`
  quantos itens têm `uploaded_at` de hoje (BRT), excluindo cancelados.
- Trava de canal (`YT_CHANNEL_ID`): confere `snippet.channelId == YT_CHANNEL_ID`;
  se divergir, grava `data/youtube_paused.json`, pausa a rede e NÃO marca como publicado.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import (
    BRT,
    SOCIAL_LOG_PATH,
    YOUTUBE_PAUSED_PATH,
    YOUTUBE_PEAK_SLOTS_BRT,
    get_max_youtube_per_day,
    get_yt_channel_id,
    get_yt_client_id,
    get_yt_client_secret,
    get_yt_refresh_token,
)
from copywriter import build_short_title, build_social_caption


def load_social_log(log_path: Path | str = SOCIAL_LOG_PATH) -> list[dict[str, Any]]:
    path = Path(log_path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_social_log(entries: list[dict[str, Any]], log_path: Path | str = SOCIAL_LOG_PATH) -> None:
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")


def is_youtube_paused(paused_path: Path | str = YOUTUBE_PAUSED_PATH) -> bool:
    return Path(paused_path).exists()


def pause_youtube(
    reason: str,
    expected_channel_id: str,
    actual_channel_id: str,
    paused_path: Path | str = YOUTUBE_PAUSED_PATH,
) -> Path:
    path = Path(paused_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "paused": True,
        "reason": reason,
        "expected_channel_id": expected_channel_id,
        "actual_channel_id": actual_channel_id,
        "paused_at": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def count_youtube_uploads_today(
    log_path: Path | str = SOCIAL_LOG_PATH,
    now_brt: datetime | None = None,
) -> int:
    """Conta uploads de YouTube realizados hoje (BRT), excluindo cancelados."""
    now = now_brt or datetime.now(BRT)
    today_str = now.strftime("%Y-%m-%d")
    count = 0
    for item in load_social_log(log_path):
        if item.get("platform") != "youtube":
            continue
        if item.get("cancelled"):
            continue
        uploaded_at = item.get("uploaded_at") or ""
        if not uploaded_at:
            continue
        try:
            dt = datetime.fromisoformat(uploaded_at.replace("Z", "+00:00")).astimezone(BRT)
            if dt.strftime("%Y-%m-%d") == today_str:
                count += 1
        except ValueError:
            continue
    return count


def remaining_youtube_quota_today(
    log_path: Path | str = SOCIAL_LOG_PATH,
    max_per_day: int | None = None,
    now_brt: datetime | None = None,
) -> int:
    limit = get_max_youtube_per_day() if max_per_day is None else max_per_day
    used = count_youtube_uploads_today(log_path=log_path, now_brt=now_brt)
    return max(0, limit - used)


def next_available_publish_slot(
    log_path: Path | str = SOCIAL_LOG_PATH,
    now_brt: datetime | None = None,
) -> datetime:
    """Escolhe o próximo horário de pico BRT livre (com >=15 min de folga), pulando slots ocupados."""
    now = now_brt or datetime.now(BRT)
    min_time = now + timedelta(minutes=15)

    occupied_iso: set[str] = set()
    for item in load_social_log(log_path):
        if item.get("platform") == "youtube" and not item.get("cancelled") and item.get("scheduled_for"):
            try:
                dt = datetime.fromisoformat(item["scheduled_for"].replace("Z", "+00:00")).astimezone(BRT)
                occupied_iso.add(dt.strftime("%Y-%m-%d %H:%M"))
            except ValueError:
                continue

    for day_offset in range(0, 7):
        day = (now + timedelta(days=day_offset)).date()
        for slot_str in YOUTUBE_PEAK_SLOTS_BRT:
            hh, mm = map(int, slot_str.split(":"))
            candidate = datetime(day.year, day.month, day.day, hh, mm, tzinfo=BRT)
            key = candidate.strftime("%Y-%m-%d %H:%M")
            if candidate >= min_time and key not in occupied_iso:
                return candidate

    return min_time.replace(second=0, microsecond=0)


def _build_youtube_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    client_id = get_yt_client_id()
    client_secret = get_yt_client_secret()
    refresh_token = get_yt_refresh_token()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError("Credenciais OAuth do YouTube incompletas (YT_CLIENT_ID/SECRET/REFRESH_TOKEN).")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def verify_authenticated_channel(
    service: Any,
    expected_channel_id: str | None = None,
    paused_path: Path | str = YOUTUBE_PAUSED_PATH,
) -> tuple[bool, str]:
    """Confere o canal autenticado antes do upload; pausa se divergir de YT_CHANNEL_ID."""
    expected = (expected_channel_id if expected_channel_id is not None else get_yt_channel_id()).strip()
    if not expected:
        return True, ""

    resp = service.channels().list(part="id", mine=True).execute()
    items = resp.get("items", [])
    actual = items[0]["id"] if items else ""
    if actual != expected:
        pause_youtube(
            reason="Divergência de canal antes do upload (YT_CHANNEL_ID).",
            expected_channel_id=expected,
            actual_channel_id=actual,
            paused_path=paused_path,
        )
        return False, actual
    return True, actual


def upload_short_to_youtube(
    course: dict[str, Any],
    video_path: Path | str,
    *,
    voice_variant: str = "A",
    log_path: Path | str = SOCIAL_LOG_PATH,
    paused_path: Path | str = YOUTUBE_PAUSED_PATH,
    service: Any | None = None,
    expected_channel_id: str | None = None,
) -> dict[str, Any]:
    """Faz upload resumable no YouTube Shorts com agendamento e trava de canal."""
    if is_youtube_paused(paused_path):
        return {"status": "paused", "reason": "youtube_paused.json ativo"}

    if remaining_youtube_quota_today(log_path=log_path) <= 0:
        return {"status": "quota_reached", "reason": "Limite diário MAX_YOUTUBE_PER_DAY atingido"}

    yt = service or _build_youtube_service()
    expected = (expected_channel_id if expected_channel_id is not None else get_yt_channel_id()).strip()

    ok_channel, actual_id = verify_authenticated_channel(yt, expected_channel_id=expected, paused_path=paused_path)
    if not ok_channel:
        return {
            "status": "paused_channel_mismatch",
            "expected_channel_id": expected,
            "actual_channel_id": actual_id,
        }

    publish_dt = next_available_publish_slot(log_path=log_path)
    publish_at_utc = publish_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    body = {
        "snippet": {
            "title": build_short_title(course),
            "description": build_social_caption(course, platform="youtube"),
            "tags": ["concursos", "concursopublico", "shorts", "hotmart", course["concurso"]],
            "categoryId": "27",  # Education
            "defaultLanguage": "pt-BR",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at_utc,
            "selfDeclaredMadeForKids": False,
        },
    }

    if service is None:
        from googleapiclient.http import MediaFileUpload

        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    else:
        media = str(video_path)

    response = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    video_id = response.get("id", "")
    resp_channel_id = response.get("snippet", {}).get("channelId", "")

    # Trava obrigatória pós-resposta: snippet.channelId == YT_CHANNEL_ID
    if expected and resp_channel_id and resp_channel_id != expected:
        pause_youtube(
            reason="Divergência de snippet.channelId na resposta do upload.",
            expected_channel_id=expected,
            actual_channel_id=resp_channel_id,
            paused_path=paused_path,
        )
        return {
            "status": "paused_channel_mismatch",
            "video_id": video_id,
            "expected_channel_id": expected,
            "actual_channel_id": resp_channel_id,
        }

    now_iso = datetime.now(timezone.utc).isoformat()
    remote_url = f"https://www.youtube.com/shorts/{video_id}" if video_id else ""
    entry = {
        "course_id": course["course_id"],
        "curso_num": int(course["curso_num"]),
        "concurso": course["concurso"],
        "title": course["title"],
        "hotmart_code": course.get("hotmart_code", ""),
        "price": course.get("price"),
        "platform": "youtube",
        "video_id": video_id,
        "remote_url": remote_url,
        "voice_variant": voice_variant,
        "scheduled_for": publish_dt.isoformat(),
        "uploaded_at": now_iso,
        "cancelled": False,
    }
    entries = load_social_log(log_path)
    entries.append(entry)
    save_social_log(entries, log_path)

    return {"status": "uploaded", **entry}
