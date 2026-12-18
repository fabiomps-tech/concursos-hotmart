"""Gerador da vitrine estática com SEO programático (`dist/`).

Gera:
- Home (`/index.html`) com aviso de afiliado, destaques (Edital Aberto, Mais Clicado,
  Maior Desconto / Novidade), busca instantânea (`27`, `nº 27`, `#27`, concurso, banca, área)
  e filtros pelas 9 áreas oficiais.
- Páginas por área (`/area/<slug>/index.html`)
- Páginas individuais (`/curso/<slug>/index.html`)
- Páginas obrigatórias (`/privacidade/index.html`, `/termos/index.html`)
- `sitemap.xml` e `robots.txt`
"""

from __future__ import annotations

import html
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from affiliate import build_course_hotmart_link
from config import (
    AREAS_OFICIAIS,
    BRT,
    DIST_DIR,
    PRICE_DISCLAIMER,
    VITRINE_CLICKS_PATH,
    get_affiliate_disclosure,
    get_channel_invite_link,
    get_click_tracker_url,
    get_site_name,
    get_site_url,
)
from database import Database
from scraper import slugify, strip_accents


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _format_brl(value: float | None) -> str:
    if value is None:
        return ""
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _discount_pct(course: dict[str, Any]) -> int:
    price = course.get("price")
    original = course.get("original_price")
    if price and original and original > price:
        return int(round((1.0 - (price / original)) * 100))
    return 0


def _load_click_counts(clicks_path: Path = VITRINE_CLICKS_PATH) -> dict[str, int]:
    if not clicks_path.exists():
        return {}
    try:
        data = json.loads(clicks_path.read_text(encoding="utf-8"))
        by_slug = data.get("by_slug", {})
        if isinstance(by_slug, dict):
            return {
                str(k): int(v.get("total", v) if isinstance(v, dict) else v)
                for k, v in by_slug.items()
            }
    except Exception:
        return {}
    return {}


def _status_badge_class(status: str) -> str:
    norm = strip_accents(status).lower()
    if "aberto" in norm:
        return "badge-open"
    if "autorizado" in norm:
        return "badge-auth"
    return "badge-prev"


def _render_card(course: dict[str, Any], root_prefix: str = "") -> str:
    num = int(course["curso_num"])
    slug = course["slug"]
    title = _esc(course["title"])
    concurso = _esc(course["concurso"])
    area = _esc(course["area"])
    banca = _esc(course.get("banca") or "Banca a definir")
    status = str(course.get("status_edital") or "Previsto").upper()
    status_cls = _status_badge_class(status)
    produtor = _esc(course.get("produtor") or "Produtor oficial Hotmart")
    garantia = int(course.get("garantia_dias") or 7)
    beneficio = _esc(
        course.get("beneficio_curto")
        or "Preparação estruturada com foco no edital e questões comentadas."
    )
    tracked_url = _esc(
        course.get("tracked_url")
        or build_course_hotmart_link(course["hotmart_url"], "vitrine", curso_num=num, slug=slug)
    )
    detail_url = f"{root_prefix}curso/{slug}/"

    price = course.get("price")
    original = course.get("original_price")
    installments = _esc(course.get("installments") or "")
    disc = _discount_pct(course)

    if price is not None:
        old_html = (
            f'<span class="price-old">De {_format_brl(original)}</span>'
            if original and original > price
            else ""
        )
        disc_html = f'<span class="badge-disc">-{disc}%</span>' if disc > 0 else ""
        inst_html = f'<div class="price-inst">ou {installments}</div>' if installments else ""
        price_block = f"""
        <div class="price-box">
          {old_html} {disc_html}
          <div class="price-now">{_format_brl(price)}</div>
          {inst_html}
        </div>
        """
    else:
        price_block = """
        <div class="price-box price-variable">
          <div class="price-now">Consulte o lote atual</div>
          <div class="price-inst">Valor atualizado diretamente na página oficial</div>
        </div>
        """

    image_url = (course.get("image_url") or "").strip()
    image_credit = _esc(course.get("image_credit") or "Imagem ilustrativa")
    if image_url:
        media_html = (
            f'<div class="card-media"><img src="{_esc(image_url)}" alt="{title}" loading="lazy">'
            f'<span class="img-credit">{image_credit}</span></div>'
        )
    else:
        media_html = (
            f'<div class="card-media card-media-fallback">'
            f'<span class="fallback-concurso">{concurso}</span>'
            f'<span class="fallback-area">{area}</span>'
            f'</div>'
        )

    search_index = _esc(
        strip_accents(
            f"{num} nº {num} #{num} {course['concurso']} {course['title']} "
            f"{course.get('banca', '')} {course['area']} {status}"
        ).lower()
    )

    price_data = "" if price is None else f"{price:.2f}"
    return f"""
    <article class="card"
      data-num="{num}"
      data-area="{_esc(slugify(course['area']))}"
      data-search="{search_index}">
      <div class="card-top">
        <span class="badge-num">nº {num}</span>
        <span class="badge-status {status_cls}">{_esc(status)}</span>
      </div>
      {media_html}
      <div class="card-body">
        <div class="card-meta">
          <span class="meta-chip">{area}</span>
          <span class="meta-chip">Banca: {banca}</span>
        </div>
        <h3 class="card-title"><a href="{detail_url}">{title}</a></h3>
        <p class="card-producer">Por {produtor}</p>
        <p class="card-benefit">{beneficio}</p>
        {price_block}
        <div class="guarantee-row">🛡️ {garantia} dias de garantia Hotmart</div>
        <p class="card-disclaimer">{_esc(PRICE_DISCLAIMER)}</p>
        <div class="card-actions">
          <a class="btn-cta track-click"
             href="{tracked_url}"
             target="_blank"
             rel="noopener noreferrer sponsored"
             data-slug="{_esc(slug)}"
             data-concurso="{concurso}"
             data-area="{area}"
             data-price="{price_data}"
             data-num="{num}">
            Ver Curso na Hotmart →
          </a>
          <a class="btn-secondary" href="{detail_url}">Detalhes</a>
        </div>
      </div>
    </article>
    """


def _base_layout(
    title: str,
    description: str,
    body_html: str,
    canonical_url: str,
    root_prefix: str = "",
) -> str:
    site_name = _esc(get_site_name())
    disclosure = _esc(get_affiliate_disclosure())
    telegram_url = _esc(get_channel_invite_link())
    tracker_url = _esc(get_click_tracker_url())
    year = datetime.now(BRT).year

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_esc(title)}</title>
  <meta name="description" content="{_esc(description)}">
  <link rel="canonical" href="{_esc(canonical_url)}">
  <link rel="stylesheet" href="{root_prefix}assets/style.css">
</head>
<body data-tracker-url="{tracker_url}">
  <div class="disclosure-bar" role="note">
    <div class="container">{disclosure}</div>
  </div>
  <header class="site-header">
    <div class="container header-inner">
      <a class="brand" href="{root_prefix}">🎓 {site_name}</a>
      <nav class="main-nav" aria-label="Navegação principal">
        <a href="{root_prefix}">Vitrine</a>
        <a href="{root_prefix}privacidade/">Privacidade</a>
        <a href="{root_prefix}termos/">Termos</a>
        <a class="nav-tg" href="{telegram_url}" target="_blank" rel="noopener noreferrer">📲 Telegram Reserva</a>
      </nav>
    </div>
  </header>
  <main class="container">
    {body_html}
  </main>
  <footer class="site-footer">
    <div class="container">
      <p><strong>{site_name}</strong> — Divulgação transparente de cursos preparatórios na Hotmart (#publi).</p>
      <p class="footer-note">Não garantimos aprovação em concursos públicos; os resultados dependem da dedicação individual do estudante. {_esc(PRICE_DISCLAIMER)}</p>
      <p class="footer-links">
        <a href="{root_prefix}privacidade/">Política de Privacidade</a> ·
        <a href="{root_prefix}termos/">Termos de Uso</a> ·
        <a href="{telegram_url}" target="_blank" rel="noopener noreferrer">Canal Reserva no Telegram</a> ·
        © {year}
      </p>
    </div>
  </footer>
  <script src="{root_prefix}assets/app.js" defer></script>
</body>
</html>
"""


STYLE_CSS = """
:root {
  --bg: #0f172a;
  --surface: #1e293b;
  --surface-2: #0b1220;
  --text: #f8fafc;
  --muted: #94a3b8;
  --accent: #facc15;
  --accent-dark: #ca8a04;
  --green: #22c55e;
  --blue: #38bdf8;
  --border: #334155;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
}
a { color: inherit; }
.container { max-width: 1180px; margin: 0 auto; padding: 0 16px; }
.disclosure-bar {
  background: #172554;
  color: #dbeafe;
  font-size: 0.84rem;
  padding: 8px 0;
  border-bottom: 1px solid #1e3a8a;
}
.site-header {
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
  padding: 14px 0;
  position: sticky;
  top: 0;
  z-index: 20;
}
.header-inner { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }
.brand { font-weight: 800; font-size: 1.2rem; text-decoration: none; color: var(--accent); }
.main-nav { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; font-size: 0.92rem; }
.main-nav a { text-decoration: none; color: var(--muted); }
.main-nav a:hover { color: var(--text); }
.main-nav .nav-tg { background: #0ea5e9; color: #082f49; font-weight: 700; padding: 6px 12px; border-radius: 999px; }
.hero { padding: 28px 0 18px; }
.hero h1 { margin: 0 0 8px; font-size: clamp(1.5rem, 3vw, 2.2rem); }
.hero p { margin: 0 0 18px; color: var(--muted); }
.search-wrap { display: flex; gap: 10px; margin-bottom: 16px; }
.search-input {
  width: 100%;
  padding: 14px 16px;
  border-radius: 12px;
  border: 2px solid var(--border);
  background: var(--surface);
  color: var(--text);
  font-size: 1rem;
}
.search-input:focus { outline: none; border-color: var(--accent); }
.area-filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 24px; }
.filter-btn {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 7px 14px;
  cursor: pointer;
  font-size: 0.88rem;
}
.filter-btn.active, .filter-btn:hover { background: var(--accent); color: #0f172a; border-color: var(--accent); font-weight: 700; }
.highlights { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 14px; margin-bottom: 28px; }
.highlight-box {
  background: linear-gradient(135deg, #1e293b, #0f172a);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px;
}
.highlight-label { font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--accent); font-weight: 800; }
.highlight-box h3 { margin: 6px 0 4px; font-size: 1rem; }
.highlight-box a { text-decoration: none; color: var(--blue); font-size: 0.9rem; font-weight: 600; }
.section-title { font-size: 1.25rem; margin: 12px 0 16px; display: flex; justify-content: space-between; align-items: center; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 18px; margin-bottom: 36px; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 16px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.card.hidden { display: none; }
.card-top { display: flex; justify-content: space-between; align-items: center; padding: 12px 14px 8px; }
.badge-num {
  background: var(--accent);
  color: #0f172a;
  font-weight: 900;
  padding: 4px 10px;
  border-radius: 8px;
  font-size: 0.92rem;
}
.badge-status { font-size: 0.75rem; font-weight: 800; padding: 4px 9px; border-radius: 999px; }
.badge-open { background: #14532d; color: #86efac; }
.badge-auth { background: #1e3a8a; color: #93c5fd; }
.badge-prev { background: #334155; color: #e2e8f0; }
.card-media { position: relative; height: 150px; background: var(--surface-2); overflow: hidden; }
.card-media img { width: 100%; height: 100%; object-fit: cover; display: block; }
.img-credit {
  position: absolute; bottom: 4px; right: 6px;
  background: rgba(15, 23, 42, 0.78); color: #cbd5e1;
  font-size: 0.68rem; padding: 2px 6px; border-radius: 4px;
}
.card-media-fallback {
  display: flex; flex-direction: column; justify-content: center; align-items: center;
  background: linear-gradient(135deg, #1d4ed8, #0f172a);
  padding: 16px; text-align: center;
}
.fallback-concurso { font-size: 1.4rem; font-weight: 900; color: var(--accent); }
.fallback-area { font-size: 0.85rem; color: #cbd5e1; margin-top: 4px; }
.card-body { padding: 14px; display: flex; flex-direction: column; flex: 1; }
.card-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.meta-chip { background: var(--surface-2); color: var(--muted); font-size: 0.78rem; padding: 3px 8px; border-radius: 6px; }
.card-title { margin: 0 0 4px; font-size: 1.05rem; }
.card-title a { text-decoration: none; }
.card-producer { margin: 0 0 8px; font-size: 0.84rem; color: var(--muted); }
.card-benefit { margin: 0 0 12px; font-size: 0.9rem; color: #e2e8f0; }
.price-box { background: var(--surface-2); padding: 10px 12px; border-radius: 10px; margin-bottom: 10px; }
.price-old { text-decoration: line-through; color: var(--muted); font-size: 0.84rem; margin-right: 6px; }
.badge-disc { background: #166534; color: #bbf7d0; font-size: 0.75rem; font-weight: 800; padding: 2px 6px; border-radius: 6px; }
.price-now { font-size: 1.35rem; font-weight: 900; color: var(--green); }
.price-variable .price-now { font-size: 1.05rem; color: var(--accent); }
.price-inst { font-size: 0.86rem; color: #cbd5e1; }
.guarantee-row { font-size: 0.84rem; color: #93c5fd; margin-bottom: 8px; font-weight: 600; }
.card-disclaimer { font-size: 0.75rem; color: var(--muted); margin: 0 0 12px; }
.card-actions { margin-top: auto; display: flex; gap: 8px; }
.btn-cta {
  flex: 1; text-align: center; text-decoration: none;
  background: var(--green); color: #052e16; font-weight: 800;
  padding: 11px 12px; border-radius: 10px;
}
.btn-cta:hover { filter: brightness(1.06); }
.btn-secondary {
  text-decoration: none; background: var(--surface-2); color: var(--text);
  border: 1px solid var(--border); padding: 11px 12px; border-radius: 10px; font-size: 0.9rem;
}
.legal-page, .detail-page {
  background: var(--surface); border: 1px solid var(--border);
  border-radius: 16px; padding: 24px; margin: 24px 0;
}
.site-footer {
  border-top: 1px solid var(--border);
  padding: 24px 0 36px;
  color: var(--muted);
  font-size: 0.88rem;
  margin-top: 24px;
}
.footer-links a { color: var(--blue); text-decoration: none; }
.empty-msg { display: none; padding: 24px; text-align: center; color: var(--muted); }
"""


APP_JS = """
(function () {
  function normalize(str) {
    return (str || "")
      .toString()
      .normalize("NFD")
      .replace(/[\\u0300-\\u036f]/g, "")
      .toLowerCase()
      .trim();
  }

  var searchInput = document.getElementById("vitrine-search");
  var filterBtns = document.querySelectorAll(".filter-btn");
  var cards = document.querySelectorAll(".card");
  var emptyMsg = document.getElementById("empty-results");
  var countEl = document.getElementById("results-count");
  var activeArea = "all";

  function applyFilters() {
    var raw = searchInput ? searchInput.value : "";
    var q = normalize(raw);
    var numMatch = q.match(/^(?:n[ºo°]?\\s*|#)?(\\d+)$/);
    var visible = 0;

    cards.forEach(function (card) {
      var areaOk = activeArea === "all" || card.dataset.area === activeArea;
      var textOk = true;
      if (numMatch) {
        textOk = card.dataset.num === numMatch[1];
      } else if (q) {
        textOk = (card.dataset.search || "").indexOf(q) !== -1;
      }
      var show = areaOk && textOk;
      card.classList.toggle("hidden", !show);
      if (show) visible += 1;
    });

    if (emptyMsg) emptyMsg.style.display = visible === 0 ? "block" : "none";
    if (countEl) countEl.textContent = visible + " curso(s)";
  }

  if (searchInput) {
    searchInput.addEventListener("input", applyFilters);
  }
  filterBtns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      filterBtns.forEach(function (b) { b.classList.remove("active"); });
      btn.classList.add("active");
      activeArea = btn.dataset.area || "all";
      applyFilters();
    });
  });

  // Rastreamento gratuito de cliques via Cloudflare Worker (navigator.sendBeacon)
  var trackerUrl = (document.body.dataset.trackerUrl || "").replace(/\\/+$/, "");
  if (trackerUrl) {
    document.addEventListener("click", function (ev) {
      var link = ev.target.closest(".track-click");
      if (!link) return;
      var payload = JSON.stringify({
        slug: link.dataset.slug || "",
        concurso: link.dataset.concurso || "",
        area: link.dataset.area || "",
        price: link.dataset.price ? Number(link.dataset.price) : null,
        curso_num: link.dataset.num ? Number(link.dataset.num) : null
      });
      var endpoint = trackerUrl + "/track";
      if (navigator.sendBeacon) {
        navigator.sendBeacon(endpoint, new Blob([payload], { type: "text/plain" }));
      } else {
        fetch(endpoint, { method: "POST", body: payload, keepalive: true }).catch(function () {});
      }
    });
  }
})();
"""


def _pick_highlights(courses: list[dict[str, Any]], clicks: dict[str, int]) -> list[tuple[str, dict[str, Any]]]:
    if not courses:
        return []
    highlights: list[tuple[str, dict[str, Any]]] = []
    used_ids: set[str] = set()

    # 1. Edital Aberto
    open_courses = [c for c in courses if "aberto" in strip_accents(c.get("status_edital", "")).lower()]
    if open_courses:
        pick = open_courses[-1]
        highlights.append(("🔥 Edital Aberto", pick))
        used_ids.add(pick["course_id"])

    # 2. Mais Clicado
    remaining = [c for c in courses if c["course_id"] not in used_ids] or courses
    most_clicked = max(remaining, key=lambda c: (clicks.get(c["slug"], 0), c["curso_num"]))
    highlights.append(("📈 Mais Clicado", most_clicked))
    used_ids.add(most_clicked["course_id"])

    # 3. Maior Desconto / Novidade
    remaining = [c for c in courses if c["course_id"] not in used_ids] or courses
    best_deal = max(remaining, key=lambda c: (_discount_pct(c), c["curso_num"]))
    label = f"🏷️ Maior Desconto (-{_discount_pct(best_deal)}%)" if _discount_pct(best_deal) > 0 else "🆕 Novidade"
    highlights.append((label, best_deal))
    return highlights


def build_site(
    db: Database,
    out_dir: Path | str = DIST_DIR,
    clicks_path: Path = VITRINE_CLICKS_PATH,
) -> dict[str, Any]:
    """Constrói toda a vitrine estática + páginas de SEO programático em `out_dir`."""
    dist = Path(out_dir)
    if dist.exists():
        shutil.rmtree(dist)
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    (dist / "assets" / "style.css").write_text(STYLE_CSS.strip() + "\n", encoding="utf-8")
    (dist / "assets" / "app.js").write_text(APP_JS.strip() + "\n", encoding="utf-8")

    courses = db.list_courses(channel="vitrine")
    clicks = _load_click_counts(clicks_path)
    site_name = get_site_name()
    site_url = get_site_url()

    # --- Home ---
    highlights = _pick_highlights(courses, clicks)
    hl_html = ""
    if highlights:
        boxes = []
        for label, c in highlights:
            boxes.append(
                f'<div class="highlight-box">'
                f'<div class="highlight-label">{_esc(label)} · nº {c["curso_num"]}</div>'
                f'<h3>{_esc(c["title"])}</h3>'
                f'<a href="curso/{_esc(c["slug"])}/">Ver detalhes do curso →</a>'
                f"</div>"
            )
        hl_html = f'<section class="highlights" aria-label="Destaques">{"".join(boxes)}</section>'

    filter_buttons = ['<button type="button" class="filter-btn active" data-area="all">Todas as Áreas</button>']
    for area in AREAS_OFICIAIS:
        filter_buttons.append(
            f'<button type="button" class="filter-btn" data-area="{slugify(area)}">{_esc(area)}</button>'
        )

    cards_html = "\n".join(_render_card(c, root_prefix="") for c in reversed(courses))
    area_links = " · ".join(
        f'<a href="area/{slugify(a)}/">{_esc(a)}</a>' for a in AREAS_OFICIAIS
    )

    home_body = f"""
    <section class="hero">
      <h1>Preparatórios para Concursos Públicos</h1>
      <p>Encontre pelo <strong>número do vídeo</strong> (ex.: <code>27</code>, <code>nº 27</code>, <code>#27</code>), concurso, banca ou área.</p>
      <div class="search-wrap">
        <input id="vitrine-search" class="search-input" type="search"
               placeholder="Buscar por nº (ex: 1, nº 1, #1), concurso (INSS, PF, BB), banca (Cebraspe, FGV)..."
               aria-label="Buscar cursos">
      </div>
      <div class="area-filters" role="group" aria-label="Filtrar por área">
        {"".join(filter_buttons)}
      </div>
    </section>
    {hl_html}
    <section>
      <div class="section-title">
        <span>Catálogo de Cursos</span>
        <span id="results-count" style="font-size:0.9rem;color:#94a3b8;">{len(courses)} curso(s)</span>
      </div>
      <div class="grid">{cards_html}</div>
      <p id="empty-results" class="empty-msg">Nenhum curso encontrado para este filtro.</p>
    </section>
    <section class="legal-page">
      <h2>Explorar por Área de Concurso</h2>
      <p class="footer-links">{area_links}</p>
    </section>
    """

    (dist / "index.html").write_text(
        _base_layout(
            title=f"{site_name} — Cursos e Preparatórios para Concursos Públicos",
            description="Vitrine de cursos preparatórios para concursos públicos na Hotmart com busca por número, banca e área.",
            body_html=home_body,
            canonical_url=f"{site_url}/",
            root_prefix="",
        ),
        encoding="utf-8",
    )

    sitemap_urls: list[str] = [f"{site_url}/"]

    # --- Páginas por Área (/area/<slug>/) ---
    for area in AREAS_OFICIAIS:
        area_slug = slugify(area)
        area_dir = dist / "area" / area_slug
        area_dir.mkdir(parents=True, exist_ok=True)
        area_courses = [c for c in courses if slugify(c["area"]) == area_slug]
        area_cards = (
            "\n".join(_render_card(c, root_prefix="../../") for c in reversed(area_courses))
            if area_courses
            else "<p>Nenhum curso cadastrado nesta área no momento. Confira a vitrine completa.</p>"
        )
        area_body = f"""
        <section class="hero">
          <p><a href="../../">← Voltar para a vitrine</a></p>
          <h1>Concursos — Área {_esc(area)}</h1>
          <p>Cursos preparatórios selecionados na Hotmart para a área {_esc(area)}.</p>
        </section>
        <section class="grid">{area_cards}</section>
        """
        canonical = f"{site_url}/area/{area_slug}/"
        (area_dir / "index.html").write_text(
            _base_layout(
                title=f"Concursos Área {area} | {site_name}",
                description=f"Preparatórios para concursos públicos da área {area} na Hotmart.",
                body_html=area_body,
                canonical_url=canonical,
                root_prefix="../../",
            ),
            encoding="utf-8",
        )
        sitemap_urls.append(canonical)

    # --- Páginas Individuais (/curso/<slug>/) ---
    for course in courses:
        c_dir = dist / "curso" / course["slug"]
        c_dir.mkdir(parents=True, exist_ok=True)
        canonical = f"{site_url}/curso/{course['slug']}/"
        card_html = _render_card(course, root_prefix="../../")
        detail_body = f"""
        <section class="detail-page">
          <p><a href="../../">← Voltar para a vitrine</a> · <a href="../../area/{slugify(course['area'])}/">Área {_esc(course['area'])}</a></p>
          <h1>nº {course['curso_num']} — {_esc(course['title'])}</h1>
          <p>Concurso: <strong>{_esc(course['concurso'])}</strong> · Banca: <strong>{_esc(course.get('banca') or 'A definir')}</strong> · Status: <strong>{_esc(course.get('status_edital') or 'Previsto')}</strong></p>
          <div style="max-width:460px;margin-top:16px;">{card_html}</div>
        </section>
        """
        (c_dir / "index.html").write_text(
            _base_layout(
                title=f"nº {course['curso_num']} {course['title']} | {site_name}",
                description=f"Preparatório {course['concurso']} ({course.get('banca', '')}). {course.get('beneficio_curto', '')}",
                body_html=detail_body,
                canonical_url=canonical,
                root_prefix="../../",
            ),
            encoding="utf-8",
        )
        sitemap_urls.append(canonical)

    # --- Política de Privacidade & Termos de Uso ---
    priv_dir = dist / "privacidade"
    priv_dir.mkdir(parents=True, exist_ok=True)
    priv_body = f"""
    <article class="legal-page">
      <h1>Política de Privacidade</h1>
      <p>O site <strong>{_esc(site_name)}</strong> atua como vitrine informativa e de divulgação de cursos preparatórios hospedados na plataforma Hotmart.</p>
      <h2>Coleta de dados</h2>
      <p>Não coletamos dados pessoais sensíveis nem realizamos pagamentos diretamente neste domínio. Todas as compras e cadastros ocorrem exclusivamente no ambiente seguro da Hotmart.</p>
      <h2>Métricas agregadas de cliques</h2>
      <p>Ao clicar em um botão de curso, enviamos um evento anônimo e agregado (slug do curso, concurso e área) para contabilizar o interesse geral nos cursos da vitrine, sem armazenar nome, e-mail, CPF ou endereço IP individual.</p>
      <h2>Links de afiliado (#publi)</h2>
      <p>{_esc(get_affiliate_disclosure())}</p>
    </article>
    """
    (priv_dir / "index.html").write_text(
        _base_layout(
            title=f"Política de Privacidade | {site_name}",
            description="Política de privacidade e transparência de divulgação de afiliados.",
            body_html=priv_body,
            canonical_url=f"{site_url}/privacidade/",
            root_prefix="../",
        ),
        encoding="utf-8",
    )
    sitemap_urls.append(f"{site_url}/privacidade/")

    terms_dir = dist / "termos"
    terms_dir.mkdir(parents=True, exist_ok=True)
    terms_body = f"""
    <article class="legal-page">
      <h1>Termos de Uso</h1>
      <p>Ao acessar <strong>{_esc(site_name)}</strong>, você concorda com os termos abaixo:</p>
      <ul>
        <li><strong>Natureza do serviço:</strong> divulgamos cursos de terceiros disponíveis na Hotmart como afiliado e/ou produtor. Não somos órgão público nem banca examinadora.</li>
        <li><strong>Ausência de promessa de aprovação:</strong> nenhum preparatório garante aprovação automática em concursos públicos.</li>
        <li><strong>Preços e condições:</strong> {_esc(PRICE_DISCLAIMER)}</li>
        <li><strong>Garantia e suporte:</strong> prazos de garantia, reembolso e entrega de aulas seguem as regras oficiais do produtor e da Hotmart no momento da compra.</li>
      </ul>
    </article>
    """
    (terms_dir / "index.html").write_text(
        _base_layout(
            title=f"Termos de Uso | {site_name}",
            description="Termos de uso da vitrine de cursos preparatórios para concursos públicos.",
            body_html=terms_body,
            canonical_url=f"{site_url}/termos/",
            root_prefix="../",
        ),
        encoding="utf-8",
    )
    sitemap_urls.append(f"{site_url}/termos/")

    # --- sitemap.xml e robots.txt ---
    today = datetime.now(BRT).strftime("%Y-%m-%d")
    url_nodes = "\n".join(
        f"  <url><loc>{_esc(u)}</loc><lastmod>{today}</lastmod></url>" for u in sitemap_urls
    )
    (dist / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{url_nodes}\n"
        "</urlset>\n",
        encoding="utf-8",
    )
    (dist / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n",
        encoding="utf-8",
    )

    db.set_state("last_site_build", datetime.now(BRT).isoformat())
    return {
        "out_dir": str(dist),
        "courses_count": len(courses),
        "pages_count": len(sitemap_urls),
    }
