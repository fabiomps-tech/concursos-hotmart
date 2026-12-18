"""Gerador de legendas, descrições e textos de divulgação em conformidade legal.

- YouTube / Instagram / Telegram / Bluesky mantêm o fluxo padrão da vitrine + conformidade.
- TikTok (`@vitrineconcursos`) usa formato orgânico anti-spam focado em retenção:
  - Sem URLs (`http://`, `https://`, `t.me/`), sem menção a `Hotmart`, sem preços (`R$`),
    sem parcelamentos e sem gatilhos de escassez.
  - Suporta modo `educational` (100% educativo, sem CTA comercial e sem `#publi`) e
    modo `commercial` (recomendação discreta para o perfil + `#publi` + nota sóbria).
  - Hashtags de busca real do nicho (4–5 tags, sem slugs internos como `#assinaturasbase`).
  - Validador explícito `validate_tiktok_caption` que bloqueia exportação/publicação
    caso algum padrão proibido apareça.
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
from scraper import slugify, strip_accents

FORBIDDEN_CLAIMS_RE = re.compile(
    r"(passe\s+f[áa]cil|vaga\s+garantida|aprova[çc][ãa]o\s+garantida|comenta\s+quero)",
    re.IGNORECASE,
)

# Regras estritas de qualidade para legendas orgânicas do TikTok
TIKTOK_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("url_http", re.compile(r"https?://", re.IGNORECASE)),
    ("telegram_link", re.compile(r"\bt\.me/", re.IGNORECASE)),
    ("hotmart_mention", re.compile(r"\bhotmart\b", re.IGNORECASE)),
    ("brl_price", re.compile(r"R\$\s*\d*", re.IGNORECASE)),
    ("installments", re.compile(r"\b\d+x\s+de\b", re.IGNORECASE)),
    ("scarcity_trigger", re.compile(r"condi[çc][ãa]o\s+promocional\s+por\s+tempo\s+limitado", re.IGNORECASE)),
)

# Slugs internos de catálogo que NUNCA devem virar hashtag no TikTok
INTERNAL_CATALOG_TAGS = {
    "assinaturasbase",
    "assinaturas",
    "fiscalcontrole",
    "geral",
    "todas",
    "todasasbancas",
    "bancaadefinir",
    "concursospublicosbase",
}

BANCA_HASHTAGS = {
    "cebraspe": "#cebraspe",
    "cespe": "#cebraspe",
    "fgv": "#fgv",
    "fcc": "#fcc",
    "cesgranrio": "#cesgranrio",
    "vunesp": "#vunesp",
    "ibfc": "#ibfc",
    "idecan": "#idecan",
    "quadrix": "#quadrix",
}

CONCURSO_HASHTAG_MAP = {
    "inss": ("#concursoinss", "#inss"),
    "banco do brasil": ("#concursobancodobrasil", "#bancodobrasil"),
    "policia federal": ("#policiafederal", "#concursopf"),
    "tjsc": ("#concursotjsc", "#tjsc"),
    "sefaz-go": ("#sefazgo", "#areafiscal"),
    "sefaz go": ("#sefazgo", "#areafiscal"),
    "cnu": ("#cnu", "#concursonacionalunificado"),
    "portugues": ("#portuguesparaconcursos", "#linguaportuguesa"),
    "redacao": ("#redacaoparaconcursos", "#redacao"),
    "magisterio": ("#concursoprofessor", "#pedagogia"),
    "educacao": ("#concursoprofessor", "#pedagogia"),
    "juridicas": ("#direitopenal", "#carreiraspoliciais"),
}

AREA_NICHE_HASHTAGS = {
    "policial": "#carreiraspoliciais",
    "bancaria": "#carreirabancaria",
    "tribunais": "#tribunais",
    "fiscal & controle": "#areafiscal",
    "administrativa": "#carreiraadministrativa",
    "saude": "#concursosaude",
    "educacao": "#concursoprofessor",
    "militar": "#concursomilitar",
    "assinaturas & base": "#dicasdeestudo",
}


def _format_brl(value: float | None) -> str:
    if value is None:
        return ""
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def sanitize_compliance(text: str) -> str:
    """Remove qualquer expressão proibida caso venha de texto externo."""
    return FORBIDDEN_CLAIMS_RE.sub("", text).strip()


def validate_tiktok_caption(caption: str) -> list[str]:
    """Retorna lista de violações encontradas na legenda do TikTok (vazia = válida)."""
    violations: list[str] = []
    text = str(caption or "")
    for code, pattern in TIKTOK_FORBIDDEN_PATTERNS:
        if pattern.search(text):
            violations.append(code)
    return violations


def build_tiktok_hashtags(course: dict[str, Any], *, is_commercial: bool = True) -> str:
    """Gera 4 a 5 hashtags de busca real do nicho (+ #publi somente em vídeo comercial)."""
    tags: list[str] = []

    def _add(tag: str) -> None:
        clean = re.sub(r"[^a-z0-9]", "", strip_accents(tag).lower())
        if not clean or clean in INTERNAL_CATALOG_TAGS or len(clean) < 3:
            return
        formatted = f"#{clean}"
        if formatted not in tags:
            tags.append(formatted)

    concurso_norm = strip_accents(course.get("concurso", "")).lower()
    matched_concurso = False
    for key, mapped in CONCURSO_HASHTAG_MAP.items():
        if key in concurso_norm:
            for t in mapped:
                _add(t)
            matched_concurso = True
            break

    if not matched_concurso and concurso_norm:
        raw_slug = re.sub(r"[^a-z0-9]", "", slugify(concurso_norm))
        if raw_slug and raw_slug not in INTERNAL_CATALOG_TAGS:
            _add(f"#concurso{raw_slug}" if len(raw_slug) <= 12 else f"#{raw_slug}")

    banca_norm = strip_accents(course.get("banca", "")).lower()
    for b_key, b_tag in BANCA_HASHTAGS.items():
        if b_key in banca_norm:
            _add(b_tag)
            break

    area_norm = strip_accents(course.get("area", "")).lower()
    if area_norm in AREA_NICHE_HASHTAGS:
        _add(AREA_NICHE_HASHTAGS[area_norm])

    for fallback in ("#concursopublico", "#dicasdeestudo", "#concurseiro", "#estudos"):
        if len(tags) >= 5:
            break
        _add(fallback)

    # Mantém 4 a 5 tags de busca real + #publi apenas se comercial
    final_tags = tags[:5]
    if is_commercial and "#publi" not in final_tags:
        final_tags = final_tags[:4] + ["#publi"]

    return " ".join(final_tags)


def _tiktok_value_summary(course: dict[str, Any]) -> tuple[str, str]:
    """Retorna `(texto_valor, pergunta_comentario)` focado no concurso/banca."""
    concurso = course["concurso"]
    banca = (course.get("banca") or "").strip()
    banca_norm = strip_accents(banca).lower()
    has_specific_banca = bool(banca) and "todas" not in banca_norm and "definir" not in banca_norm
    banca_ref = f"na banca {banca}" if has_specific_banca else "nas principais bancas"

    beneficio = sanitize_compliance(
        course.get("beneficio_curto")
        or f"Foco em teoria objetiva, revisão ativa e resolução de questões {banca_ref}."
    )
    # Remove menções acidentais a Hotmart ou preços vindas de texto externo
    beneficio = re.sub(r"\bhotmart\b", "", beneficio, flags=re.IGNORECASE)
    beneficio = re.sub(r"R\$\s*[\d.,]+", "", beneficio, flags=re.IGNORECASE)
    beneficio = re.sub(r"\s+", " ", beneficio).strip(" .·-")

    if has_specific_banca:
        lead = f"Estudando para {concurso} ({banca})? Um erro comum é focar só em teoria longa sem treinar o estilo de cobrança da prova. {beneficio}."
        question = f"Qual matéria mais trava seu estudo para a banca {banca}? Comenta aqui 👇"
    else:
        lead = f"Preparação para {concurso}: constância em revisão e questões comentadas faz diferença real na nota. {beneficio}."
        question = f"Qual disciplina você está priorizando agora para {concurso}? Me conta nos comentários 👇"

    return lead, question


def build_tiktok_caption(
    course: dict[str, Any],
    *,
    post_mode: str = "commercial",
) -> str:
    """Gera legenda orgânica para TikTok sem URLs, sem Hotmart, sem preços e sem escassez.

    - `post_mode="educational"`: 100% educativo, sem CTA comercial e sem `#publi`.
    - `post_mode="commercial"`: recomendação discreta no perfil + nota sóbria + `#publi`.
    """
    is_commercial = post_mode != "educational"
    lead, question = _tiktok_value_summary(course)
    hashtags = build_tiktok_hashtags(course, is_commercial=is_commercial)

    lines = [lead, "", question]
    if is_commercial:
        lines.extend(
            [
                "",
                "Se quiser conhecer o material recomendado que uso como referência, deixei reunido no meu perfil.",
                "Divulgação de afiliado (#publi). Estudo estruturado não garante aprovação automática.",
            ]
        )
    lines.extend(["", hashtags])
    caption = "\n".join(lines).strip()

    violations = validate_tiktok_caption(caption)
    if violations:
        raise ValueError(f"Legenda TikTok reprovada na validação de qualidade: {violations}")
    return caption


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


def build_social_caption(
    course: dict[str, Any],
    platform: str = "youtube",
    *,
    post_mode: str = "commercial",
) -> str:
    """Gera descrição (YouTube/Instagram) ou legenda orgânica (TikTok)."""
    if platform == "tiktok":
        return build_tiktok_caption(course, post_mode=post_mode)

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
