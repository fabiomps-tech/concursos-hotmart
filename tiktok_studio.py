"""Fila local e controle de cadência (intervalo mínimo 24h + proporção 2:1) no TikTok Studio.

- Lê pares `.mp4` + `.txt` (e `.meta.json` opcional) em `output/tiktok_prontos/`.
- Pula itens já registrados em `data/tiktok_studio_log.json`, arquivos > 3.7 MB
  ou mais antigos que 24h.
- Garante intervalo mínimo de 24h entre publicações agendadas no TikTok.
- Alterna modo de postagem em proporção 2 educativos : 1 comercial (`choose_next_post_mode`).
- `registrar(slug, agendado_para)` grava no log JSON somente após confirmação real.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import BRT, DATA_DIR, OUTPUT_DIR, YOUTUBE_PEAK_SLOTS_BRT
from copywriter import validate_tiktok_caption

TIKTOK_PRONTOS_DIR = OUTPUT_DIR / "tiktok_prontos"
TIKTOK_STUDIO_LOG_PATH = DATA_DIR / "tiktok_studio_log.json"
TIKTOK_RENDER_STATE_PATH = DATA_DIR / "tiktok_render_state.json"

MAX_FILE_SIZE_BYTES = int(3.7 * 1024 * 1024)  # 3.7 MB
MAX_AGE_HOURS = 24.0
MIN_LEAD_MINUTES = 30
MIN_INTERVAL_HOURS = 24.0

# Horários de pico BRT para publicação no TikTok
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


def load_render_state(state_path: Path | str = TIKTOK_RENDER_STATE_PATH) -> dict[str, Any]:
    p = Path(state_path)
    if not p.exists():
        return {"total_generated": 0, "last_generated_at": "", "history": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"total_generated": 0, "last_generated_at": "", "history": []}
    except Exception:
        return {"total_generated": 0, "last_generated_at": "", "history": []}


def save_render_state(state: dict[str, Any], state_path: Path | str = TIKTOK_RENDER_STATE_PATH) -> None:
    p = Path(state_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def choose_next_post_mode(
    state_path: Path | str = TIKTOK_RENDER_STATE_PATH,
    *,
    requested_mode: str = "auto",
) -> str:
    """Alterna 2 vídeos 100% educativos para cada 1 comercial (0->edu, 1->edu, 2->com, ...)."""
    req = (requested_mode or "auto").strip().lower()
    if req in {"educational", "commercial"}:
        return req
    state = load_render_state(state_path)
    total = int(state.get("total_generated", 0))
    return "commercial" if (total % 3 == 2) else "educational"


def can_generate_tiktok_now(
    state_path: Path | str = TIKTOK_RENDER_STATE_PATH,
    *,
    min_interval_hours: float = MIN_INTERVAL_HOURS,
    now_utc: datetime | None = None,
) -> bool:
    """Garante intervalo mínimo de 24h entre gerações/uploads de vídeo para o TikTok."""
    state = load_render_state(state_path)
    last_iso = str(state.get("last_generated_at", "")).strip()
    if not last_iso:
        return True
    try:
        last_dt = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    now = now_utc or datetime.now(timezone.utc)
    return (now - last_dt) >= timedelta(hours=min_interval_hours)


def record_tiktok_generation(
    slug: str,
    post_mode: str,
    *,
    state_path: Path | str = TIKTOK_RENDER_STATE_PATH,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    state = load_render_state(state_path)
    state["total_generated"] = int(state.get("total_generated", 0)) + 1
    state["last_generated_at"] = now.isoformat()
    history = list(state.get("history", []))
    history.append({"slug": slug, "post_mode": post_mode, "generated_at": now.isoformat()})
    state["history"] = history[-60:]
    save_render_state(state, state_path)
    return state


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

        meta_path = mp4.with_suffix(".meta.json")
        post_mode = "commercial"
        is_commercial = True
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                post_mode = str(meta.get("post_mode", "commercial"))
                is_commercial = bool(meta.get("is_commercial", post_mode != "educational"))
            except Exception:
                pass

        eligible.append(
            {
                "slug": slug,
                "video_path": str(mp4.resolve()),
                "caption_path": str(txt.resolve()),
                "caption": caption,
                "post_mode": post_mode,
                "is_commercial": is_commercial,
                "caption_violations": validate_tiktok_caption(caption),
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
    min_interval_hours: float = MIN_INTERVAL_HOURS,
    slots_brt: tuple[str, ...] = TIKTOK_SLOTS_BRT,
) -> list[datetime]:
    """Calcula os próximos `count` horários livres em BRT (-03:00), respeitando >= 24h entre vídeos."""
    if count <= 0:
        return []

    now = now_brt.astimezone(BRT) if now_brt else datetime.now(BRT)
    min_time = now + timedelta(minutes=min_lead_minutes)
    min_gap = timedelta(hours=min_interval_hours)

    scheduled_dts: list[datetime] = []
    for item in load_log(log_path):
        sched = item.get("agendado_para") or ""
        if not sched:
            continue
        try:
            dt = datetime.fromisoformat(sched.replace("Z", "+00:00")).astimezone(BRT)
            scheduled_dts.append(dt)
        except ValueError:
            continue

    picked: list[datetime] = []
    for day_offset in range(0, max(14, count * 2 + 5)):
        day = (now + timedelta(days=day_offset)).date()
        for slot_str in slots_brt:
            hh, mm = map(int, slot_str.split(":"))
            candidate = datetime(day.year, day.month, day.day, hh, mm, tzinfo=BRT)
            if candidate < min_time:
                continue
            # Garante intervalo mínimo de 24h em relação a qualquer post já agendado ou já escolhido
            if any(abs(candidate - existing) < min_gap for existing in scheduled_dts):
                continue
            picked.append(candidate)
            scheduled_dts.append(candidate)
            if len(picked) >= count:
                return picked

    return picked


def registrar(
    slug: str,
    agendado_para: datetime | str,
    *,
    log_path: Path | str = TIKTOK_STUDIO_LOG_PATH,
    video_path: str = "",
    post_mode: str = "commercial",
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
        "post_mode": post_mode,
        "registrado_em": datetime.now(BRT).isoformat(),
    }
    entries = load_log(log_path)
    entries.append(entry)
    save_log(entries, log_path)
    return entry
