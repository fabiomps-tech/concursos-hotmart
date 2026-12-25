"""Orquestração principal: sincronização da fila, seleção de Shorts e trava anti-duplicata.

Regras:
1. Vitrine antes dos Shorts: se houver cursos na fila fora de `posted_courses`,
   atualiza o banco e reconstrói/publica a vitrine antes de renderizar vídeos.
2. Janela e rotação:
   - Prioridade 1: adicionados nas últimas 24h ainda sem vídeo na janela de bloqueio.
   - Prioridade 2: reserva de 72h ainda sem vídeo na janela de bloqueio.
   - Prioridade 3: `evergreen: true` após `EVERGREEN_COOLDOWN_DAYS` (14 dias) com novo ângulo.
3. Trava anti-duplicata:
   - Bloqueia pelo código do hotlink Hotmart E pelas 5 primeiras palavras normalizadas
     do título (sem acentos), nos últimos `REPEAT_WINDOW_DAYS` (7–14 dias) e dentro do
     mesmo disparo.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cf_pages_upload import deploy_to_cloudflare_pages
from config import (
    DIST_DIR,
    FILA_PATH,
    OUTPUT_DIR,
    SOCIAL_LOG_PATH,
    YOUTUBE_PAUSED_PATH,
    get_cf_account_id,
    get_cf_api_token,
    get_evergreen_cooldown_days,
    get_repeat_window_days,
)
from database import Database
from instagram_client import publish_reel_to_instagram
from media_generator import generate_short_video, generate_tiktok_video, render_course_card_png
from scraper import load_queue, title_fingerprint
from site_builder import build_site
from telegram_client import post_course_to_telegram
from bluesky_client import post_course_to_bluesky
from tiktok_client import publish_tiktok_draft
from tiktok_studio import (
    MIN_GENERATION_INTERVAL_HOURS,
    can_generate_tiktok_now,
    choose_next_post_mode,
    pick_course_for_tiktok,
    record_tiktok_generation,
)
from youtube_client import (
    is_youtube_paused,
    load_social_log,
    remaining_youtube_quota_today,
    upload_short_to_youtube,
)


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def sync_queue_to_db(
    db: Database,
    fila_path: Path | str = FILA_PATH,
) -> dict[str, Any]:
    """Sincroniza `data/cursos_fila.json` para `posted_courses` e `price_history`."""
    queue = load_queue(fila_path)
    existing_ids = db.get_posted_course_ids()
    new_courses: list[dict[str, Any]] = []

    for course in queue:
        is_new = course["course_id"] not in existing_ids
        db.upsert_course(course)
        db.record_price_snapshot(
            course_key=course["hotmart_code"] or course["course_id"],
            price=course.get("price"),
            original_price=course.get("original_price"),
            installments=course.get("installments", ""),
        )
        if is_new:
            new_courses.append(course)

    return {
        "total_queue": len(queue),
        "new_courses": new_courses,
        "new_count": len(new_courses),
    }


def has_unposted_queue_items(
    db: Database,
    fila_path: Path | str = FILA_PATH,
) -> bool:
    queue = load_queue(fila_path)
    posted = db.get_posted_course_ids()
    return any(c["course_id"] not in posted for c in queue)


def run_deals_update(
    db: Database,
    *,
    fila_path: Path | str = FILA_PATH,
    dist_dir: Path | str = DIST_DIR,
    deploy: bool = True,
    notify_channels: bool = True,
) -> dict[str, Any]:
    """Executa o ciclo completo de atualização da vitrine e canais de texto."""
    sync_res = sync_queue_to_db(db, fila_path=fila_path)
    site_res = build_site(db, out_dir=dist_dir)

    deploy_res: dict[str, Any] = {"skipped": True}
    if deploy and get_cf_account_id() and get_cf_api_token():
        deploy_res = deploy_to_cloudflare_pages(dist_dir=dist_dir, dry_run=False)

    notifications: list[dict[str, Any]] = []
    if notify_channels:
        for course in sync_res["new_courses"]:
            card_path = OUTPUT_DIR / "cards" / f"{course['slug']}_card.png"
            render_course_card_png(course, card_path)
            tg_res = post_course_to_telegram(course, card_path=card_path)
            bsky_res = post_course_to_bluesky(course)
            notifications.append({"course_id": course["course_id"], "telegram": tg_res, "bluesky": bsky_res})

    return {
        "sync": {"total_queue": sync_res["total_queue"], "new_count": sync_res["new_count"]},
        "site": site_res,
        "deploy": deploy_res,
        "notifications": notifications,
    }


def _recent_blocked_keys(
    db: Database,
    log_path: Path | str,
    now_utc: datetime,
    window_days: int,
) -> tuple[set[str], set[str], dict[str, int]]:
    """Retorna (blocked_hotmart_codes, blocked_title_fps, prior_counts_by_course_id)."""
    cutoff = now_utc - timedelta(days=window_days)
    blocked_codes: set[str] = set()
    blocked_fps: set[str] = set()
    prior_counts: dict[str, int] = {}

    courses_by_id = {c["course_id"]: c for c in db.list_courses()}

    # 1. Verifica social_log.json
    for item in load_social_log(log_path):
        if item.get("cancelled"):
            continue
        cid = item.get("course_id", "")
        if cid:
            prior_counts[cid] = prior_counts.get(cid, 0) + 1
        dt = _parse_iso(item.get("uploaded_at", ""))
        if dt and dt >= cutoff:
            code = (item.get("hotmart_code") or "").lower()
            if code:
                blocked_codes.add(code)
            title = item.get("title") or courses_by_id.get(cid, {}).get("title", "")
            if title:
                blocked_fps.add(title_fingerprint(title, words=5))

    # 2. Verifica published_videos no SQLite
    for row in db.list_published_videos(include_cancelled=False):
        cid = row.get("course_id", "")
        if cid:
            prior_counts[cid] = max(prior_counts.get(cid, 0), 1)
        dt = _parse_iso(row.get("published_at", ""))
        if dt and dt >= cutoff:
            course = courses_by_id.get(cid)
            if course:
                if course.get("hotmart_code"):
                    blocked_codes.add(course["hotmart_code"].lower())
                blocked_fps.add(title_fingerprint(course["title"], words=5))

    return blocked_codes, blocked_fps, prior_counts


def select_courses_for_shorts(
    db: Database,
    limit: int = 2,
    *,
    log_path: Path | str = SOCIAL_LOG_PATH,
    now_utc: datetime | None = None,
    repeat_window_days: int | None = None,
    evergreen_cooldown_days: int | None = None,
) -> list[tuple[dict[str, Any], int]]:
    """Seleciona até `limit` cursos seguindo 24h → 72h → evergreen (14d) com trava anti-duplicata.

    Retorna lista de `(course, variant_offset)` onde `variant_offset` altera o ângulo
    do gancho em reentradas evergreen.
    """
    now = now_utc or datetime.now(timezone.utc)
    rep_days = get_repeat_window_days() if repeat_window_days is None else repeat_window_days
    ev_days = get_evergreen_cooldown_days() if evergreen_cooldown_days is None else evergreen_cooldown_days

    blocked_codes, blocked_fps, prior_counts = _recent_blocked_keys(db, log_path, now, rep_days)
    ev_blocked_codes, ev_blocked_fps, _ = _recent_blocked_keys(db, log_path, now, ev_days)

    courses = db.list_courses(channel="youtube")
    selected: list[tuple[dict[str, Any], int]] = []
    batch_codes: set[str] = set()
    batch_fps: set[str] = set()

    def _can_pick(course: dict[str, Any], b_codes: set[str], b_fps: set[str]) -> bool:
        code = (course.get("hotmart_code") or "").lower()
        fp = title_fingerprint(course["title"], words=5)
        if code and (code in b_codes or code in batch_codes):
            return False
        if fp and (fp in b_fps or fp in batch_fps):
            return False
        return True

    def _mark_picked(course: dict[str, Any], offset: int) -> None:
        code = (course.get("hotmart_code") or "").lower()
        fp = title_fingerprint(course["title"], words=5)
        if code:
            batch_codes.add(code)
        if fp:
            batch_fps.add(fp)
        selected.append((course, offset))

    cut_24h = now - timedelta(hours=24)
    cut_72h = now - timedelta(hours=72)

    # Ordena do mais recente para o mais antigo
    ordered = sorted(
        courses,
        key=lambda c: (_parse_iso(c.get("added_at", "")) or datetime.min.replace(tzinfo=timezone.utc)),
        reverse=True,
    )

    # 1. Janela 24h (novos sem vídeo)
    for c in ordered:
        if len(selected) >= limit:
            break
        added = _parse_iso(c.get("added_at", ""))
        if added and added >= cut_24h and prior_counts.get(c["course_id"], 0) == 0:
            if _can_pick(c, blocked_codes, blocked_fps):
                _mark_picked(c, 0)

    # 2. Reserva 72h (sem vídeo ainda)
    for c in ordered:
        if len(selected) >= limit:
            break
        added = _parse_iso(c.get("added_at", ""))
        if added and cut_72h <= added < cut_24h and prior_counts.get(c["course_id"], 0) == 0:
            if _can_pick(c, blocked_codes, blocked_fps):
                _mark_picked(c, 0)

    # 3. Qualquer curso ainda inédito (caso fila inicial tenha mais de 72h)
    for c in ordered:
        if len(selected) >= limit:
            break
        if prior_counts.get(c["course_id"], 0) == 0:
            if _can_pick(c, blocked_codes, blocked_fps):
                _mark_picked(c, 0)

    # 4. Evergreen após cooldown (14 dias) com novo ângulo de gancho
    for c in ordered:
        if len(selected) >= limit:
            break
        if not c.get("evergreen"):
            continue
        if _can_pick(c, ev_blocked_codes, ev_blocked_fps):
            offset = prior_counts.get(c["course_id"], 0)
            _mark_picked(c, offset)

    return selected


def _generate_tiktok(
    course: dict[str, Any],
    *,
    output_dir: Path | str,
    variant_offset: int = 0,
    offline_mock: bool = False,
) -> dict[str, Any]:
    """Gera 1 vídeo do TikTok, salva o pacote pronto e registra a geração."""
    ready_dir = Path(output_dir) / "tiktok_prontos"
    mode = choose_next_post_mode(requested_mode=os.getenv("TIKTOK_POST_MODE", "auto"), enforce_warmup=True)
    media = generate_tiktok_video(
        course,
        output_dir=ready_dir,
        post_mode=mode,
        variant_offset=variant_offset,
        offline_mock=offline_mock,
    )
    res = publish_tiktok_draft(course, media["video_path"], ready_dir=ready_dir, post_mode=mode)
    res["cover_path"] = media["cover_path"]
    record_tiktok_generation(course["slug"], mode)
    return res


def run_daily_tiktok(
    db: Database,
    *,
    output_dir: Path | str = OUTPUT_DIR,
    offline_mock: bool = False,
) -> dict[str, Any]:
    """Gera o vídeo diário do TikTok, com ou sem curso novo para o YouTube.

    Um erro aqui não interrompe a rodada: os Shorts já enviados precisam ser registrados na main.
    """
    if not can_generate_tiktok_now(min_interval_hours=MIN_GENERATION_INTERVAL_HOURS):
        return {"status": "skipped_cadence", "platform": "tiktok"}
    pick = pick_course_for_tiktok(db.list_courses(channel="youtube"))
    if pick is None:
        return {"status": "no_courses", "platform": "tiktok"}
    course, repeats = pick
    try:
        return _generate_tiktok(course, output_dir=output_dir, variant_offset=repeats, offline_mock=offline_mock)
    except Exception as exc:
        print(f"::warning::Vídeo diário do TikTok falhou ({course['slug']}): {exc}")
        return {"status": "error", "platform": "tiktok", "slug": course["slug"], "error": str(exc)}


def run_publish_shorts(
    db: Database,
    limit: int = 2,
    *,
    fila_path: Path | str = FILA_PATH,
    dist_dir: Path | str = DIST_DIR,
    output_dir: Path | str = OUTPUT_DIR,
    log_path: Path | str = SOCIAL_LOG_PATH,
    paused_path: Path | str = YOUTUBE_PAUSED_PATH,
    offline_mock: bool = False,
    youtube_service: Any | None = None,
    skip_youtube_upload: bool = False,
) -> dict[str, Any]:
    """Pipeline completo: Vitrine antes dos Shorts → seleção → render → publicação."""
    # Regra 7.1: Vitrine antes dos Shorts
    vitrine_updated = False
    if has_unposted_queue_items(db, fila_path=fila_path):
        run_deals_update(db, fila_path=fila_path, dist_dir=dist_dir, deploy=not offline_mock, notify_channels=False)
        vitrine_updated = True

    if is_youtube_paused(paused_path):
        return {
            "status": "paused",
            "reason": "data/youtube_paused.json ativo",
            "vitrine_updated": vitrine_updated,
            "published": [],
        }

    quota = remaining_youtube_quota_today(log_path=log_path)
    effective_limit = min(limit, quota) if not skip_youtube_upload else limit
    if effective_limit <= 0:
        return {
            "status": "quota_reached",
            "vitrine_updated": vitrine_updated,
            "published": [],
            "tiktok_diario": run_daily_tiktok(db, output_dir=output_dir, offline_mock=offline_mock),
        }

    picks = select_courses_for_shorts(db, limit=effective_limit, log_path=log_path)
    results: list[dict[str, Any]] = []

    for course, variant_offset in picks:
        media = generate_short_video(
            course,
            output_dir=output_dir,
            variant_offset=variant_offset,
            offline_mock=offline_mock,
        )

        yt_res: dict[str, Any] = {"status": "skipped"}
        if not skip_youtube_upload:
            yt_res = upload_short_to_youtube(
                course,
                media["video_path"],
                voice_variant=media["voice_variant"],
                log_path=log_path,
                paused_path=paused_path,
                service=youtube_service,
            )
            if yt_res.get("status") == "uploaded":
                db.record_published_video(
                    course_id=course["course_id"],
                    platform="youtube",
                    video_path=media["video_path"],
                    remote_url=yt_res.get("remote_url", ""),
                    remote_id=yt_res.get("video_id", ""),
                    voice_variant=media["voice_variant"],
                    scheduled_for=yt_res.get("scheduled_for", ""),
                )
            elif yt_res.get("status") == "paused_channel_mismatch":
                results.append({"course_id": course["course_id"], "media": media, "youtube": yt_res})
                break

        ig_res = publish_reel_to_instagram(
            course,
            media["video_path"],
            log_path=log_path,
            ready_dir=Path(output_dir) / "instagram_prontos",
        )
        results.append(
            {
                "course_id": course["course_id"],
                "curso_num": course["curso_num"],
                "media": media,
                "youtube": yt_res,
                "instagram": ig_res,
            }
        )

    # TikTok: 1 vídeo por dia, com escolha própria de curso (independe do que subiu no YouTube)
    return {
        "status": "ok",
        "vitrine_updated": vitrine_updated,
        "selected_count": len(picks),
        "published": results,
        "tiktok_diario": run_daily_tiktok(db, output_dir=output_dir, offline_mock=offline_mock),
    }
