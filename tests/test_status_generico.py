"""Curso genérico (sem banca/concurso específico) nunca pode sair como 'Edital Aberto'."""

import json

from copywriter import build_short_title, build_social_caption
from scraper import STATUS_SEM_EDITAL, load_queue


def _fila(tmp_path, banca: str, status: str):
    path = tmp_path / "fila.json"
    path.write_text(
        json.dumps(
            [
                {
                    "title": "Curso Teste",
                    "concurso": "Redação para Concursos",
                    "banca": banca,
                    "status_edital": status,
                    "hotmart_url": "https://go.hotmart.com/A1",
                }
            ]
        ),
        encoding="utf-8",
    )
    return load_queue(path)[0]


def test_generico_nao_anuncia_edital_aberto(tmp_path):
    course = _fila(tmp_path, "Todas as Bancas", "Edital Aberto")
    assert course["status_edital"] == STATUS_SEM_EDITAL
    textos = build_short_title(course) + build_social_caption(course, platform="youtube")
    assert "edital aberto" not in textos.lower()


def test_concurso_especifico_mantem_status(tmp_path):
    assert _fila(tmp_path, "FCC", "Edital Aberto")["status_edital"] == "Edital Aberto"
    assert _fila(tmp_path, "Cesgranrio", "Previsto")["status_edital"] == "Previsto"


def test_fila_real_sem_generico_com_edital_aberto():
    for course in load_queue():
        if "todas" in course["banca"].lower():
            assert course["status_edital"] == STATUS_SEM_EDITAL, course["concurso"]
