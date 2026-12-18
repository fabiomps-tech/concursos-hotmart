"""Testes da refatoração orgânica do TikTok (@vitrineconcursos).

Cobre:
1. Legendas sem URLs, sem t.me, sem Hotmart, sem R$, sem escassez; #publi só em comercial.
2. Hashtags de busca real (4-5 tags, sem slugs internos como #assinaturasbase).
3. Validador de qualidade bloqueando padrões proibidos.
4. Roteiro em 3 blocos (utilidade -> dica -> CTA/pergunta) + vídeo/capa orgânicos.
5. Cadência mínima de 24h + proporção 2 educativos : 1 comercial.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2

from auto_tiktok_studio import schedule_single_video
from copywriter import build_tiktok_caption, build_tiktok_hashtags, validate_tiktok_caption
from media_generator import HEIGHT, WIDTH, _is_confirmed_edital_aberto, generate_tiktok_video
from scraper import load_queue
from tiktok_studio import can_generate_tiktok_now, choose_next_post_mode, record_tiktok_generation
from voice_script import build_tiktok_voice_script


def _sample_course(status_edital: str = "Previsto") -> dict:
    return {
        "course_id": "curso_3",
        "curso_num": 3,
        "slug": "banco-do-brasil-3",
        "title": "Banco do Brasil — Matemática: Curso Teórico com Questões Cesgranrio",
        "concurso": "Banco do Brasil",
        "area": "Bancária",
        "banca": "Cesgranrio",
        "status_edital": status_edital,
        "produtor": "Julio Cesar",
        "price": 109.90,
        "original_price": 199.90,
        "installments": "12x de R$ 11,36",
        "garantia_dias": 7,
        "beneficio_curto": "Curso teórico de Matemática com questões comentadas no estilo Cesgranrio.",
        "hotmart_url": "https://go.hotmart.com/T109047127D",
        "evergreen": True,
        "added_at": "2026-12-18T11:36:00-03:00",
    }


def test_tiktok_caption_commercial_and_educational_have_zero_spam_signals():
    course = _sample_course()

    cap_com = build_tiktok_caption(course, post_mode="commercial")
    assert validate_tiktok_caption(cap_com) == []
    assert "http://" not in cap_com.lower()
    assert "https://" not in cap_com.lower()
    assert "t.me/" not in cap_com.lower()
    assert "hotmart" not in cap_com.lower()
    assert "r$" not in cap_com.lower()
    assert "procure o nº" not in cap_com.lower()
    assert "#publi" in cap_com.lower()
    assert "meu perfil" in cap_com.lower()
    assert "não garante aprovação automática" in cap_com.lower()

    cap_edu = build_tiktok_caption(course, post_mode="educational")
    assert validate_tiktok_caption(cap_edu) == []
    assert "#publi" not in cap_edu.lower()
    assert "meu perfil" not in cap_edu.lower()
    assert "?" in cap_edu


def test_tiktok_hashtags_avoid_internal_catalog_slugs():
    course = load_queue()[0]  # area="Assinaturas & Base"
    tags_edu = build_tiktok_hashtags(course, is_commercial=False)
    assert "#assinaturasbase" not in tags_edu.lower()
    assert "#publi" not in tags_edu.lower()
    assert 4 <= len(tags_edu.split()) <= 5

    tags_com = build_tiktok_hashtags(_sample_course(), is_commercial=True)
    assert "#cesgranrio" in tags_com.lower()
    assert "#publi" in tags_com.lower()
    assert 4 <= len(tags_com.split()) <= 5


def test_validator_blocks_forbidden_caption_before_upload():
    bad = "Confira em https://vitrine-concursos.pages.dev na Hotmart por R$ 99,00 ou t.me/canal"
    violations = validate_tiktok_caption(bad)
    assert "url_http" in violations
    assert "telegram_link" in violations
    assert "hotmart_mention" in violations
    assert "brl_price" in violations

    # schedule_single_video deve bloquear imediatamente sem tocar no Playwright
    res = schedule_single_video(
        page=None,
        item={"slug": "teste-bad", "caption": bad, "video_path": "fake.mp4"},
        target_dt=datetime.now(timezone.utc),
    )
    assert res["status"] == "blocked_caption_quality"
    assert len(res["violations"]) >= 3


def test_tiktok_voice_script_3_blocks_and_edital_status_rule():
    c_prev = _sample_course(status_edital="Previsto")
    c_open = _sample_course(status_edital="Edital Aberto")
    assert _is_confirmed_edital_aberto(c_prev) is False
    assert _is_confirmed_edital_aberto(c_open) is True

    sc_edu = build_tiktok_voice_script(c_prev, post_mode="educational")
    assert sc_edu["is_commercial"] is False
    assert "hotmart" not in sc_edu["script"].lower()
    assert "vitrine" not in sc_edu["script"].lower()
    assert "r$" not in sc_edu["script"].lower()
    assert "cesgranrio" in sc_edu["script"].lower()

    sc_com = build_tiktok_voice_script(c_prev, post_mode="commercial")
    assert sc_com["is_commercial"] is True
    assert "meu perfil" in sc_com["cta_question"].lower()
    assert "hotmart" not in sc_com["script"].lower()


def test_tiktok_cadence_24h_and_2_to_1_educational_ratio(tmp_path: Path):
    state = tmp_path / "tiktok_render_state.json"
    t0 = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

    assert can_generate_tiktok_now(state, now_utc=t0) is True
    assert choose_next_post_mode(state) == "educational"
    record_tiktok_generation("v1", "educational", state_path=state, now_utc=t0)

    # 12h depois ainda está bloqueado pela trava de 24h
    assert can_generate_tiktok_now(state, now_utc=t0 + timedelta(hours=12)) is False
    assert can_generate_tiktok_now(state, now_utc=t0 + timedelta(hours=24)) is True

    # 2º post: educativo; 3º post: comercial (proporção 2:1)
    assert choose_next_post_mode(state) == "educational"
    record_tiktok_generation("v2", "educational", state_path=state, now_utc=t0 + timedelta(hours=24))
    assert choose_next_post_mode(state) == "commercial"
    record_tiktok_generation("v3", "commercial", state_path=state, now_utc=t0 + timedelta(hours=48))
    assert choose_next_post_mode(state) == "educational"


def test_generate_tiktok_video_dry_run_offline_creates_cover_meta_and_9x16_mp4(tmp_path: Path):
    course = _sample_course(status_edital="Previsto")
    res = generate_tiktok_video(
        course,
        output_dir=tmp_path,
        post_mode="educational",
        offline_mock=True,
    )
    assert Path(res["video_path"]).exists()
    assert Path(res["cover_path"]).exists()
    assert Path(res["caption_path"]).exists()
    assert Path(res["meta_path"]).exists()
    assert res["post_mode"] == "educational"
    assert res["is_commercial"] is False

    cap = cv2.VideoCapture(res["video_path"])
    try:
        assert int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) == WIDTH
        assert int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) == HEIGHT
    finally:
        cap.release()
