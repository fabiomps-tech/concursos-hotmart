"""Fila local e controle de horários para agendamento no TikTok Studio.

- Lê pares `.mp4` + `.txt` prontos em `output/tiktok_prontos/`.
- Pula itens já registrados em `data/tiktok_studio_log.json`, arquivos > 3.7 MB
  ou mais antigos que 24h.
- Calcula os próximos horários livres em BRT (`-03:00`) com margem mínima de 30 min.
- `registrar(slug, agendado_para)` grava no log JSON somente após confirmação real.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import BRT, DATA_DIR, OUTPUT_DIR, YOUTUBE_PEAK_SLOTS_BRT

TIKTOK_PRONTOS_DIR = OUTPUT_DIR / "tiktok_prontos"
TIKTOK_STUDIO_LOG_PATH = DATA_DIR / "tiktok_studio_log.json"

MAX_FILE_SIZE_BYTES = int(3.7 * 1024 * 1024)  # 3.7 MB
MAX_AGE_HOURS = 24.0
MIN_LEAD_MINUTES = 30

# Horários de pico BRT para publicação no TikTok (alinhados com o projeto)
TIKTOK_SLOTS_BRT: tuple[str, ...] = YOUTUBE_PEAK_SLOTS_BRT


def load_log(log_path: Path | str = TIKTOK_STUDIO_LOG_PATH) -> list[dict[str, Any]]:
    p = Path(log_path)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_log(entries: list[dict[str, Any]], log_path: Path | str = TIKTOK_STUDIO_LOG_PATH) -> None:
    p = Path(log_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")


def registered_slugs(log_path: Path | str = TIKTOK_STUDIO_LOG_PATH) -> set[str]:
    return {str(item.get("slug", "")).strip() for item in load_log(log_path) if item.get("slug")}


def list_eligible_videos(
    prontos_dir: Path | str = TIKTOK_PRONTOS_DIR,
    *,
    log_path: Path | str = TIKTOK_STUDIO_LOG_PATH,
    max_size_bytes: int = MAX_FILE_SIZE_BYTES,
    max_age_hours: float = MAX_AGE_HOURS,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Lista pares `.mp4` + `.txt` elegíveis para agendamento no TikTok Studio."""
    root = Path(prontos_dir)
    if not root.exists():
        return []

    now = now_utc or datetime.now(timezone.utc)
    done = registered_slugs(log_path)
    eligible: list[dict[str, Any]] = []

    for mp4 in sorted(root.glob("*.mp4"), key=lambda p: p.stat().st_mtime):
        slug = mp4.stem
        txt = mp4.with_suffix(".txt")
        if slug in done:
            continue
        if not txt.exists():
            continue

        stat = mp4.stat()
        if stat.st_size <= 0 or stat.st_size > max_size_bytes:
            continue

        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        age_hours = (now - mtime).total_seconds() / 3600.0
        if age_hours > max_age_hours:
            continue

        caption = txt.read_text(encoding="utf-8").strip()
        if not caption:
            continue

        eligible.append(
            {
                "slug": slug,
                "video_path": str(mp4.resolve()),
                "caption_path": str(txt.resolve()),
                "caption": caption,
                "size_bytes": stat.st_size,
                "age_hours": round(age_hours, 2),
            }
        )

    return eligible


def next_free_slots(
    count: int = 1,
    *,
    log_path: Path | str = TIKTOK_STUDIO_LOG_PATH,
    now_brt: datetime | None = None,
    min_lead_minutes: int = MIN_LEAD_MINUTES,
    slots_brt: tuple[str, ...] = TIKTOK_SLOTS_BRT,
) -> list[datetime]:
    """Calcula os próximos `count` horários livres em BRT (-03:00), com margem >= 30 min."""
    if count <= 0:
        return []

    now = now_brt.astimezone(BRT) if now_brt else datetime.now(BRT)
    min_time = now + timedelta(minutes=min_lead_minutes)

    occupied: set[str] = set()
    for item in load_log(log_path):
        sched = item.get("agendado_para") or ""
        if not sched:
            continue
        try:
            dt = datetime.fromisoformat(sched.replace("Z", "+00:00")).astimezone(BRT)
            occupied.add(dt.strftime("%Y-%m-%d %H:%M"))
        except ValueError:
            continue

    picked: list[datetime] = []
    for day_offset in range(0, 14):
        day = (now + timedelta(days=day_offset)).date()
        for slot_str in slots_brt:
            hh, mm = map(int, slot_str.split(":"))
            candidate = datetime(day.year, day.month, day.day, hh, mm, tzinfo=BRT)
            key = candidate.strftime("%Y-%m-%d %H:%M")
            if candidate >= min_time and key not in occupied:
                picked.append(candidate)
                occupied.add(key)
                if len(picked) >= count:
                    return picked

    return picked


def registrar(
    slug: str,
    agendado_para: datetime | str,
    *,
    log_path: Path | str = TIKTOK_STUDIO_LOG_PATH,
    video_path: str = "",
) -> dict[str, Any]:
    """Registra agendamento confirmado em `data/tiktok_studio_log.json`."""
    if isinstance(agendado_para, datetime):
        sched_iso = agendado_para.astimezone(BRT).isoformat()
    else:
        sched_iso = str(agendado_para).strip()

    entry = {
        "slug": slug.strip(),
        "agendado_para": sched_iso,
        "video_path": video_path,
        "registrado_em": datetime.now(BRT).isoformat(),
    }
    entries = load_log(log_path)
    entries.append(entry)
    save_log(entries, log_path)
    return entry
