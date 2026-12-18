"""Testes da Etapa 6: anti-duplicata, janela 24h→72h→evergreen e conferir_precos."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent import select_courses_for_shorts
from conferir_precos import check_course_price, confirm_private, list_upcoming_shorts, load_cancellations
from database import Database
from youtube_client import count_youtube_uploads_today, save_social_log


def _make_course(num: int, title: str, code: str, added_at: datetime, evergreen: bool = False):
    return {
        "course_id": f"curso_{num}",
        "curso_num": num,
        "slug": f"conc-{num}",
        "title": title,
        "concurso": f"Concurso {num}",
        "area": "Administrativa",
        "banca": "Cebraspe",
        "status_edital": "Edital Aberto",
        "produtor": "Escola",
        "price": 200.0,
        "original_price": 400.0,
        "installments": "12x de R$ 20,00",
        "garantia_dias": 7,
        "beneficio_curto": "Aulas e PDFs.",
        "hotmart_url": f"https://go.hotmart.com/{code}",
        "hotmart_code": code.lower(),
        "image_url": "",
        "evergreen": evergreen,
        "added_at": added_at.isoformat(),
    }


def test_selection_priority_24h_72h_and_evergreen(tmp_path: Path):
    now = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)
    db = Database(tmp_path / "cursos.db")
    log_path = tmp_path / "social_log.json"

    c_24h = _make_course(1, "Curso INSS Novo 2026", "CODE1", now - timedelta(hours=5))
    c_72h = _make_course(2, "Curso Policia Federal 2026", "CODE2", now - timedelta(hours=40))
    c_ev = _make_course(3, "Curso Banco do Brasil Evergreen", "CODE3", now - timedelta(days=30), evergreen=True)
    for c in (c_24h, c_72h, c_ev):
        db.upsert_course(c)

    # Evergreen foi publicado há 20 dias -> elegível após cooldown de 14 dias
    save_social_log(
        [
            {
                "course_id": "curso_3",
                "title": c_ev["title"],
                "hotmart_code": "code3",
                "platform": "youtube",
                "uploaded_at": (now - timedelta(days=20)).isoformat(),
                "cancelled": False,
            }
        ],
        log_path,
    )

    picks = select_courses_for_shorts(db, limit=3, log_path=log_path, now_utc=now)
    assert [c["course_id"] for c, _ in picks] == ["curso_1", "curso_2", "curso_3"]
    # Evergreen retorna com variant_offset >= 1 para mudar ângulo do gancho
    assert picks[2][1] >= 1


def test_anti_duplicate_blocks_hotlink_and_normalized_title_prefix(tmp_path: Path):
    now = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)
    db = Database(tmp_path / "cursos.db")
    log_path = tmp_path / "social_log.json"

    # Mesmo código hotlink OU mesmas 5 primeiras palavras sem acento
    c1 = _make_course(1, "Preparatório Polícia Federal Agente Completo", "SAME99", now - timedelta(hours=1))
    c2 = _make_course(2, "Preparatorio Policia Federal Agente Completo Turma B", "DIFF88", now - timedelta(hours=2))
    c3 = _make_course(3, "Curso Diferente TRT Analista Judiciario", "SAME99", now - timedelta(hours=2))
    for c in (c1, c2, c3):
        db.upsert_course(c)

    # Dentro do mesmo disparo, apenas 1 deles pode passar
    picks = select_courses_for_shorts(db, limit=3, log_path=log_path, now_utc=now)
    assert len(picks) == 1

    # Depois de publicado hoje, nenhum dos 3 pode sair no segundo disparo
    save_social_log(
        [
            {
                "course_id": c1["course_id"],
                "title": c1["title"],
                "hotmart_code": "same99",
                "platform": "youtube",
                "uploaded_at": now.isoformat(),
                "cancelled": False,
            }
        ],
        log_path,
    )
    picks2 = select_courses_for_shorts(db, limit=3, log_path=log_path, now_utc=now)
    assert picks2 == []


def test_conferir_precos_cancels_above_5pct_and_frees_quota(tmp_path: Path):
    now = datetime.now(timezone.utc)
    db = Database(tmp_path / "cursos.db")
    log_path = tmp_path / "social_log.json"
    cancel_path = tmp_path / "cancelar_shorts.json"

    save_social_log(
        [
            {
                "course_id": "curso_1",
                "curso_num": 1,
                "platform": "youtube",
                "video_id": "vid_abc",
                "price": 200.0,
                "scheduled_for": (now + timedelta(hours=2)).isoformat(),
                "uploaded_at": now.isoformat(),
                "cancelled": False,
            }
        ],
        log_path,
    )
    assert len(list_upcoming_shorts(hours=4, log_path=log_path, now_utc=now)) == 1
    assert count_youtube_uploads_today(log_path) == 1

    # Aumento de 3% -> mantém
    keep = check_course_price("curso_1", preco_atual=206.0, log_path=log_path, cancel_path=cancel_path, db=db)
    assert keep["action"] == "manter"

    # Aumento de 10% (>5%) -> cancela e libera cota diária
    canc = check_course_price("curso_1", preco_atual=220.0, log_path=log_path, cancel_path=cancel_path, db=db)
    assert canc["action"] == "cancelar"
    assert count_youtube_uploads_today(log_path) == 0
    assert load_cancellations(cancel_path)["curso_1"]["status"] == "cancelar"

    conf = confirm_private("curso_1", cancel_path=cancel_path)
    assert conf["status"] == "confirmado_privado"
