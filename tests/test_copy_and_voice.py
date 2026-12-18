"""Testes da Etapa 3: copywriter, roteiro de voz, A/B e regras de CTA."""

from __future__ import annotations

from config import PRICE_DISCLAIMER
from copywriter import build_bluesky_post, build_short_title, build_social_caption, build_telegram_post
from scraper import load_queue
from voice_script import VOICE_A, VOICE_B, build_voice_script, select_voice


def test_voice_script_has_vitrine_cta_and_no_telegram():
    course = load_queue()[0]
    res = build_voice_script(course, voice_ab=True, use_gemini=False)
    script_lower = res["script"].lower()

    assert f"procure o número {course['curso_num']} na vitrine, no link do perfil!" in script_lower
    assert "t.me" not in script_lower
    assert "comenta quero" not in script_lower
    assert "pode mudar a qualquer momento" in script_lower
    assert res["voice_variant"] in {"A", "B"}
    assert res["voice_name"] in {VOICE_A, VOICE_B}


def test_voice_ab_deterministic_and_off_forces_voice_a():
    v1 = select_voice("curso_10", voice_ab=True)
    v2 = select_voice("curso_10", voice_ab=True)
    assert v1 == v2

    off_variant, off_voice = select_voice("curso_10", voice_ab=False)
    assert off_variant == "A"
    assert off_voice == VOICE_A

    # Em 20 IDs distintos deve haver distribuição entre A e B
    variants = {select_voice(f"curso_{i}", voice_ab=True)[0] for i in range(1, 25)}
    assert variants == {"A", "B"}


def test_variable_lot_course_omits_price_in_script_and_caption():
    course = load_queue()[2]  # Banco do Brasil com price=None
    res = build_voice_script(course)
    assert "garantia direto na hotmart" in res["price_anchor"].lower()
    assert "0 reais" not in res["script"].lower()

    caption = build_social_caption(course, platform="youtube")
    assert "vitrine" in caption.lower()
    assert f"Procure o nº {course['curso_num']}." in caption
    assert "📲 Reserva: editais e cursos no Telegram" in caption
    assert PRICE_DISCLAIMER in caption
    assert "#publi" in caption


def test_short_title_telegram_and_bluesky():
    course = load_queue()[0]
    title = build_short_title(course)
    assert len(title) <= 100
    assert "Nº 1" in title

    tg = build_telegram_post(course)
    assert "src=telegram" in tg["tracked_url"]
    assert PRICE_DISCLAIMER in tg["text"]

    bsky = build_bluesky_post(course)
    assert len(bsky) <= 300
    assert "src=bluesky" in bsky
