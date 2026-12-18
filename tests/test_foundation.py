"""Testes da Etapa 1: config, affiliate (Hotmart), scraper (fila) e database."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from affiliate import build_course_hotmart_link, build_hotmart_link, extract_hotmart_code, is_hotmart_url
from config import env
from database import Database
from scraper import load_queue, title_fingerprint


def test_env_always_strips_whitespace(monkeypatch):
    monkeypatch.setenv("TEST_SECRET_KEY", "  abc123\r\n  ")
    assert env("TEST_SECRET_KEY") == "abc123"


def test_hotmart_link_preserves_existing_query_params():
    url = "https://go.hotmart.com/A12345678B?ap=oferta2026&offDiscount=PROMO"
    tracked = build_hotmart_link(url, channel="youtube", sck="curso_27")
    parsed = urlparse(tracked)
    qs = parse_qs(parsed.query)

    assert is_hotmart_url(url)
    assert qs["ap"] == ["oferta2026"]
    assert qs["offDiscount"] == ["PROMO"]
    assert qs["src"] == ["youtube"]
    assert qs["sck"] == ["curso_27"]


def test_hotmart_recognizes_all_domains_and_extracts_code():
    assert is_hotmart_url("https://go.hotmart.com/X11111111Y")
    assert is_hotmart_url("https://pay.hotmart.com/Z22222222W?checkoutMode=10")
    assert is_hotmart_url("https://hotmart.com/pt-br/marketplace/produtos/curso-inss/P33333333Q")
    assert not is_hotmart_url("https://example.com/curso")

    assert extract_hotmart_code("https://go.hotmart.com/X11111111Y?ap=1") == "x11111111y"
    assert extract_hotmart_code("https://pay.hotmart.com/Z22222222W") == "z22222222w"
    assert (
        extract_hotmart_code("https://hotmart.com/pt-br/marketplace/produtos/curso-inss/P33333333Q")
        == "p33333333q"
    )


def test_non_hotmart_url_is_unchanged():
    raw = "https://exemplo.com/pagina?foo=bar"
    assert build_hotmart_link(raw, "vitrine", "curso_1") == raw


def test_queue_fixed_curso_num_and_append_only(tmp_path: Path):
    fila = tmp_path / "cursos_fila.json"
    items = [
        {
            "title": "Curso INSS Completo",
            "concurso": "INSS",
            "area": "Administrativa",
            "hotmart_url": "https://go.hotmart.com/A1",
            "added_at": "2026-12-18T08:00:00-03:00",
        },
        {
            "title": "Curso Polícia Federal",
            "concurso": "Polícia Federal",
            "area": "Policial",
            "hotmart_url": "https://go.hotmart.com/B2",
            "added_at": "2026-12-18T09:00:00-03:00",
        },
    ]
    fila.write_text(json.dumps(items), encoding="utf-8")
    loaded = load_queue(fila)
    assert [c["curso_num"] for c in loaded] == [1, 2]
    assert [c["course_id"] for c in loaded] == ["curso_1", "curso_2"]

    # Append-only mantém números anteriores imutáveis
    items.append(
        {
            "title": "Curso Banco do Brasil",
            "concurso": "BB",
            "area": "Bancária",
            "hotmart_url": "https://go.hotmart.com/C3",
            "added_at": "2026-12-18T10:00:00-03:00",
        }
    )
    fila.write_text(json.dumps(items), encoding="utf-8")
    loaded2 = load_queue(fila)
    assert [c["curso_num"] for c in loaded2] == [1, 2, 3]
    assert loaded2[0]["course_id"] == "curso_1"
    assert loaded2[2]["course_id"] == "curso_3"


def test_title_fingerprint_normalizes_accents():
    fp1 = title_fingerprint("Preparatório Polícia Federal — Agente e Escrivão Completo")
    fp2 = title_fingerprint("Preparatorio Policia Federal Agente Escrivao 2026")
    assert fp1 == "preparatorio policia federal agente e"
    assert fp2.startswith("preparatorio policia federal agente")


def test_database_tables_and_channel_tracking(tmp_path: Path):
    db = Database(tmp_path / "cursos.db")
    course = {
        "course_id": "curso_1",
        "curso_num": 1,
        "slug": "inss-1",
        "title": "Curso Completo INSS",
        "concurso": "INSS",
        "area": "Administrativa",
        "banca": "Cebraspe",
        "status_edital": "Edital Aberto",
        "produtor": "Escola X",
        "price": 297.0,
        "original_price": 597.0,
        "installments": "12x de R$ 29,64",
        "garantia_dias": 7,
        "beneficio_curto": "Videoaulas e questões.",
        "hotmart_url": "https://go.hotmart.com/A10000001K",
        "hotmart_code": "a10000001k",
        "image_url": "",
        "evergreen": True,
        "added_at": "2026-12-18T08:00:00-03:00",
    }
    db.upsert_course(course)

    vitrine_view = db.get_course("curso_1", channel="vitrine")
    telegram_view = db.get_course("curso_1", channel="telegram")
    assert vitrine_view is not None
    assert telegram_view is not None
    assert "src=vitrine" in vitrine_view["tracked_url"]
    assert "sck=curso_1" in vitrine_view["tracked_url"]
    assert "src=telegram" in telegram_view["tracked_url"]
    assert vitrine_view["tracked_url"] == build_course_hotmart_link(
        course["hotmart_url"], channel="vitrine", curso_num=1
    )

    db.record_price_snapshot("a10000001k", 297.0, 597.0, "12x de R$ 29,64", "2026-12-18")
    assert len(db.get_price_history("a10000001k")) == 1

    db.log_user_search("INSS", user_id="42", results_count=1)
    db.log_user_search("inss ", user_id="43", results_count=1)
    top = db.get_top_searches()
    assert top[0]["term"] == "inss"
    assert top[0]["total"] == 2

    db.set_state("last_site_build", "2026-12-18T08:00:00Z")
    assert db.get_state("last_site_build") == "2026-12-18T08:00:00Z"
