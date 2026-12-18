"""Gerador de legendas, descrições e textos de divulgação em conformidade legal.

Regras fixas:
- Sem promessa de aprovação garantida (CDC art. 37, CONAR, Hotmart).
- Transparência obrigatória (`#publi` / link de afiliado).
- Aviso fixo de preço sem data/hora (`PRICE_DISCLAIMER`).
- Descrições (YouTube) e legendas (TikTok/Instagram) abrem com chamada da vitrine
  + `Procure o nº {n}.` + `SITE_URL`, seguido da linha de reserva do Telegram:
  `📲 Reserva: editais e cursos no Telegram <CHANNEL_INVITE_LINK>`.
"""

from __future__ import annotations

import re
from typing import Any

from affiliate import build_course_hotmart_link
from config import (
    PRICE_DISCLAIMER,
    get_channel_invite_link,
    get_site_name,
    get_site_url,
)
from scraper import slugify

FORBIDDEN_CLAIMS_RE = re.compile(
    r"(passe\s+f[áa]cil|vaga\s+garantida|aprova[çc][ãa]o\s+garantida|comenta\s+quero)",
    re.IGNORECASE,
)


def _format_brl(value: float | None) -> str:
    if value is None:
        return ""
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def sanitize_compliance(text: str) -> str:
    """Remove qualquer expressão proibida caso venha de texto externo."""
    return FORBIDDEN_CLAIMS_RE.sub("", text).strip()


def _price_summary_line(course: dict[str, Any]) -> str:
    price = course.get("price")
    original = course.get("original_price")
    installments = (course.get("installments") or "").strip()
    garantia = int(course.get("garantia_dias") or 7)

    if price is not None:
        parts = []
        if original and original > price:
            parts.append(f"De {_format_brl(original)} por {_format_brl(price)}")
        else:
            parts.append(f"Por {_format_brl(price)}")
        if installments:
            parts.append(f"(ou {installments})")
        parts.append(f"· {garantia} dias de garantia na Hotmart")
        return "💰 " + " ".join(parts)

    return f"🛡️ Garantia oficial de {garantia} dias na Hotmart — confira o lote atual no link."


def build_short_title(course: dict[str, Any]) -> str:
    """Título otimizado para YouTube Shorts (máx. 100 caracteres)."""
    num = int(course["curso_num"])
    concurso = course["concurso"]
    status = (course.get("status_edital") or "").strip()
    prefix = f"{status}: " if status else ""
    raw = f"{prefix}Preparatório {concurso} (Nº {num} na Vitrine) #concursos #shorts"
    return sanitize_compliance(raw)[:100]


def build_social_caption(course: dict[str, Any], platform: str = "youtube") -> str:
    """Gera descrição (YouTube) ou legenda (TikTok/Instagram) com CTA da vitrine + reserva Telegram."""
    num = int(course["curso_num"])
    site_url = get_site_url()
    tg_link = get_channel_invite_link()
    concurso = course["concurso"]
    banca = (course.get("banca") or "Banca a definir").strip()
    area = course.get("area", "Concursos")
    status = (course.get("status_edital") or "Previsto").strip()
    beneficio = sanitize_compliance(
        course.get("beneficio_curto")
        or "Preparação estruturada com videoaulas, PDFs e questões comentadas."
    )
    price_line = _price_summary_line(course)

    tag_concurso = re.sub(r"[^a-z0-9]", "", slugify(concurso))
    tag_area = re.sub(r"[^a-z0-9]", "", slugify(area))
    hashtags = f"#publi #concursos #concursopublico #{tag_concurso} #{tag_area}"
    if platform == "youtube":
        hashtags += " #shorts"

    lines = [
        f"🔎 Acesse o preparatório na vitrine (link no perfil)! Procure o nº {num}.",
        f"🌐 Vitrine: {site_url}",
        f"📲 Reserva: editais e cursos no Telegram {tg_link}",
        "",
        f"📘 {course['title']}",
        f"🏛️ Concurso: {concurso} | Banca: {banca} | Status: {status}",
        f"✅ {beneficio}",
        price_line,
        "",
        PRICE_DISCLAIMER,
        "ℹ️ Divulgação com link de afiliado Hotmart (#publi). Estudo estruturado não garante aprovação automática.",
        "",
        hashtags,
    ]
    return "\n".join(lines).strip()


def build_telegram_post(course: dict[str, Any]) -> dict[str, Any]:
    """Monta texto e URL rastreada para postagem no canal do Telegram."""
    num = int(course["curso_num"])
    site_url = get_site_url()
    site_name = get_site_name()
    tracked_url = build_course_hotmart_link(
        course["hotmart_url"],
        channel="telegram",
        curso_num=num,
        slug=course["slug"],
    )
    concurso = course["concurso"]
    banca = (course.get("banca") or "A definir").strip()
    status = (course.get("status_edital") or "Previsto").strip()
    beneficio = sanitize_compliance(
        course.get("beneficio_curto")
        or "Videoaulas, PDFs atualizados e questões comentadas da banca."
    )
    price_line = _price_summary_line(course)

    text = (
        f"🎓 <b>Nº {num} — {course['title']}</b>\n\n"
        f"🏛️ <b>Concurso:</b> {concurso} ({course['area']})\n"
        f"📝 <b>Banca:</b> {banca} | <b>Status:</b> {status}\n"
        f"✅ {beneficio}\n\n"
        f"{price_line}\n\n"
        f"{PRICE_DISCLAIMER}\n"
        f"🌐 Vitrine completa ({site_name}): {site_url}\n"
        f"#publi #concursos"
    )
    return {
        "text": text,
        "tracked_url": tracked_url,
        "vitrine_url": f"{site_url}/curso/{course['slug']}/",
    }


def build_bluesky_post(course: dict[str, Any]) -> str:
    """Post curto (até 300 chars) para Bluesky com link rastreado."""
    num = int(course["curso_num"])
    tracked = build_course_hotmart_link(
        course["hotmart_url"], channel="bluesky", curso_num=num, slug=course["slug"]
    )
    status = (course.get("status_edital") or "").strip()
    header = f"Nº {num} · {course['concurso']} ({status})" if status else f"Nº {num} · {course['concurso']}"
    base = (
        f"🎓 {header}\n"
        f"{_price_summary_line(course)}\n"
        f"Confira o valor atual: {tracked}\n"
        f"#publi #concursos"
    )
    return base[:300]
