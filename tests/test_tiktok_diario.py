"""Vídeo diário do TikTok independente do YouTube e limpeza segura da branch media."""

import json
from datetime import datetime, timedelta, timezone

import agent
import tiktok_studio as ts
from PIL import Image, ImageDraw

from media_generator import _fit_text, prune_media_directory
from voice_script import AREA_TIPS, BANCA_TIPS, _tiktok_objective_tip


def _course(n: int) -> dict:
    return {"slug": f"curso-{n}", "curso_num": n, "course_id": f"curso_{n}"}


def test_prune_preserva_git_do_worktree(tmp_path):
    velho = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
    (tmp_path / ".git").write_text("gitdir: x")
    (tmp_path / "v.mp4").write_text("x")
    (tmp_path / "_index.json").write_text(json.dumps({".git": velho, "v.mp4": velho}))
    res = prune_media_directory(tmp_path)
    assert (tmp_path / ".git").exists()
    assert res["removed"] == ["v.mp4"]
    assert ".git" not in json.loads((tmp_path / "_index.json").read_text())


def test_escolhe_inedito_e_depois_repete_com_slug_novo(tmp_path):
    log, state = tmp_path / "log.json", tmp_path / "state.json"
    log.write_text(json.dumps([{"slug": "curso-1"}]))
    state.write_text(json.dumps({"history": [{"slug": "curso-2", "generated_at": "2026-12-23T01:00:00+00:00"}]}))
    cursos = [_course(1), _course(2), _course(3)]
    escolha = lambda: ts.pick_course_for_tiktok(cursos, log_path=log, state_path=state)
    assert escolha()[0]["slug"] == "curso-3"  # curso-2 foi gerado antes, mas não agendado
    log.write_text(json.dumps([{"slug": "curso-1"}, {"slug": "curso-2"}, {"slug": "curso-3"}]))
    curso, repeticoes = escolha()
    assert (curso["slug"], repeticoes) == ("curso-1-v2", 1)
    log.write_text(json.dumps([{"slug": s} for s in ("curso-1", "curso-1-v2", "curso-2", "curso-3")]))
    assert escolha()[0]["slug"] == "curso-3-v2"
    assert ts.pick_course_for_tiktok([], log_path=log, state_path=state) is None


def test_erro_no_tiktok_nao_derruba_a_rodada(monkeypatch):
    class DB:
        def list_courses(self, channel="vitrine"):
            return [_course(99)]

    def quebra(*a, **k):
        raise RuntimeError("falhou")

    monkeypatch.setattr(agent, "can_generate_tiktok_now", lambda **k: True)
    monkeypatch.setattr(agent, "_generate_tiktok", quebra)
    assert agent.run_daily_tiktok(DB())["status"] == "error"
    monkeypatch.setattr(agent, "can_generate_tiktok_now", lambda **k: False)
    assert agent.run_daily_tiktok(DB())["status"] == "skipped_cadence"


def test_dica_na_tela_nunca_e_cortada():
    draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
    for dica in (*BANCA_TIPS.values(), *AREA_TIPS.values()):
        _, linhas, altura = _fit_text(draw, dica, 780, max_height=310, max_size=42)
        assert " ".join(linhas) == dica
        assert len(linhas) * altura <= 310


def test_dica_de_portugues_so_em_curso_de_portugues():
    base = {"banca": "Todas as Bancas", "area": "Assinaturas & Base"}
    assert "Português" in _tiktok_objective_tip({**base, "concurso": "Português Completo"})
    assert "Português" not in _tiktok_objective_tip({**base, "concurso": "Informática para Concursos"})
    assert "Português" not in _tiktok_objective_tip({**base, "concurso": "Raciocínio Lógico e Matemática"})
