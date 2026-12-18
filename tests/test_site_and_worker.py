"""Testes da Etapa 2: site_builder, cf_pages_upload e worker.js."""

from __future__ import annotations

from pathlib import Path

from cf_pages_upload import deploy_to_cloudflare_pages
from config import AREAS_OFICIAIS, PRICE_DISCLAIMER
from database import Database
from scraper import load_queue, slugify
from site_builder import build_site


def test_build_site_generates_seo_pages_and_legal_notices(tmp_path: Path):
    db = Database(tmp_path / "cursos.db")
    queue = load_queue()
    for c in queue:
        db.upsert_course(c)

    dist = tmp_path / "dist"
    res = build_site(db, out_dir=dist, clicks_path=tmp_path / "missing_clicks.json")
    assert res["courses_count"] == len(queue)
    assert len(queue) >= 2
    assert (dist / "index.html").exists()
    assert (dist / "sitemap.xml").exists()
    assert (dist / "robots.txt").exists()
    assert (dist / "privacidade" / "index.html").exists()
    assert (dist / "termos" / "index.html").exists()

    home_html = (dist / "index.html").read_text(encoding="utf-8")
    assert "#publi" in home_html
    assert PRICE_DISCLAIMER in home_html
    assert "nº 1" in home_html
    assert "nº 2" in home_html
    assert "src=vitrine" in home_html
    assert "sck=curso_1" in home_html
    assert "Consulte o lote atual" in home_html

    for area in AREAS_OFICIAIS:
        assert (dist / "area" / slugify(area) / "index.html").exists()

    assert (dist / "curso" / queue[0]["slug"] / "index.html").exists()
    assert (dist / "painel" / "index.html").exists()
    painel_html = (dist / "painel" / "index.html").read_text(encoding="utf-8")
    assert "noindex, nofollow" in painel_html
    assert "15 * 60" in painel_html

    dry = deploy_to_cloudflare_pages(dist_dir=dist, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["files_count"] >= 15
    assert "/index.html" in dry["manifest"]


def test_worker_js_contains_required_endpoints():
    worker_path = Path(__file__).resolve().parent.parent / "workers" / "click-tracker" / "worker.js"
    src = worker_path.read_text(encoding="utf-8")
    assert "/track" in src
    assert "/stats" in src
    assert "CLICKS_KV" in src
    assert "CLICK_TRACKER_TOKEN" in src
