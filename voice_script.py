"""Roteiro de voz determinístico (~12–15s) e seleção A/B de voz (`edge-tts`).

- Sem IA paga: roteiro 100% funcional por regras determinísticas.
- Opcionalmente pode enriquecer o gancho/benefício via Gemini free tier (`flash-lite`)
  com fallback imediato para regras locais em caso de 429/503/timeout.
- Teste A/B:
  - Voz A: `pt-BR-AntonioNeural`
  - Voz B: `pt-BR-FranciscaNeural`
  - Fixo por hash do `course_id`; `VOICE_AB=off` força Voz A.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

import requests

from config import get_gemini_api_key, get_gemini_model, is_voice_ab_enabled
from copywriter import sanitize_compliance
from scraper import strip_accents

VOICE_A = "pt-BR-ThalitaMultilingualNeural"
VOICE_B = "en-US-AndrewMultilingualNeural"

AREA_BENEFITS = {
    "policial": "Trilha direta ao ponto com legislação, simulados e questões da banca.",
    "bancaria": "Conhecimentos bancários, matemática financeira e questões comentadas.",
    "tribunais": "Aulas objetivas de direito, regimento interno e questões da banca.",
    "fiscal & controle": "Estudo estruturado de contabilidade, direito tributário e questões.",
    "administrativa": "Videoaulas diretas ao ponto, PDFs atualizados e questões comentadas.",
    "saude": "Conteúdo atualizado de SUS, legislação e questões específicas da área.",
    "educacao": "Didática, legislação educacional e bateria de questões comentadas.",
    "militar": "Aulas focadas no edital militar com exercícios e simulados.",
    "assinaturas & base": "Acesso estruturado a matérias básicas e preparação contínua.",
}


def _stable_index(seed: str, modulo: int) -> int:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % modulo


def select_voice(course_id: str, voice_ab: bool | None = None) -> tuple[str, str]:
    """Retorna `(variant, edge_tts_voice_name)`, onde variant é `'A'` ou `'B'`."""
    enabled = is_voice_ab_enabled() if voice_ab is None else voice_ab
    if not enabled:
        return ("A", VOICE_A)
    idx = _stable_index(f"voice:{course_id}", 2)
    return ("A", VOICE_A) if idx == 0 else ("B", VOICE_B)


def _format_spoken_reais(value: float) -> str:
    if abs(value - round(value)) < 0.01:
        return str(int(round(value)))
    return f"{value:.2f}".replace(".", " vírgula ")


def _deterministic_hook(course: dict[str, Any], variant_offset: int = 0) -> str:
    concurso = course["concurso"]
    status = strip_accents(course.get("status_edital", "")).lower()
    if "aberto" in status:
        hooks = [
            f"Edital aberto pro {concurso}!",
            f"Atenção: edital aberto pro {concurso}!",
            f"Vai prestar o {concurso}? O edital já está aberto!",
            f"Olha essa preparação pro edital aberto do {concurso}!",
        ]
    elif "autorizado" in status:
        hooks = [
            f"Concurso {concurso} autorizado!",
            f"Vai prestar {concurso}? Hora de sair na frente!",
            f"Preparatório completo pro {concurso}!",
            f"Olha essa condição pro {concurso}!",
        ]
    else:
        hooks = [
            f"Vai prestar {concurso}?",
            f"Preparatório completo pro {concurso}!",
            f"Olha essa condição pro {concurso}!",
            f"Quer estudar focado pro {concurso}?",
        ]
    idx = (_stable_index(f"hook:{course['course_id']}", len(hooks)) + variant_offset) % len(hooks)
    return hooks[idx]


def _deterministic_benefit(course: dict[str, Any]) -> str:
    raw = sanitize_compliance(course.get("beneficio_curto") or "")
    if raw:
        # Mantém conciso em 1 frase
        first = re.split(r"[.!?]+", raw)[0].strip()
        if first:
            return first + "."
    area_key = strip_accents(course.get("area", "")).lower()
    return AREA_BENEFITS.get(
        area_key,
        "Aulas diretas ao ponto e questões comentadas da banca.",
    )


def _price_anchor(course: dict[str, Any]) -> str:
    price = course.get("price")
    original = course.get("original_price")
    installments = (course.get("installments") or "").strip()
    garantia = int(course.get("garantia_dias") or 7)

    if price is not None and original is not None and original > price:
        return (
            f"De {_format_spoken_reais(original)} por {_format_spoken_reais(price)} "
            f"reais na Hotmart!"
        )
    if installments:
        return f"Em até {installments} na Hotmart, com {garantia} dias de garantia!"
    if price is not None:
        return (
            f"Por {_format_spoken_reais(price)} reais na Hotmart, "
            f"com {garantia} dias de garantia!"
        )
    return f"Com {garantia} dias de garantia direto na Hotmart!"


def _try_gemini_hook(course: dict[str, Any], fallback_hook: str) -> str:
    """Enriquece o gancho via Gemini free tier (flash-lite); fallback seguro em qualquer erro."""
    api_key = get_gemini_api_key()
    if not api_key:
        return fallback_hook

    model = get_gemini_model()
    endpoint = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    )
    prompt = (
        "Escreva APENAS 1 frase curta de gancho (máximo 9 palavras) em português do Brasil "
        f"para um vídeo Short sobre curso preparatório do concurso {course['concurso']} "
        f"(status: {course.get('status_edital', 'Previsto')}). "
        "Regras: nunca prometa aprovação garantida, não mencione Telegram nem 'comenta quero'."
    )
    try:
        resp = requests.post(
            endpoint,
            params={"key": api_key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=6,
        )
        if resp.status_code != 200:
            return fallback_hook
        data = resp.json()
        candidate = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        candidate = sanitize_compliance(candidate).replace("\n", " ").strip(' "\'')
        if not candidate or "t.me" in candidate.lower() or len(candidate.split()) > 12:
            return fallback_hook
        return candidate
    except Exception:
        return fallback_hook


def _guard_video_text(text: str) -> str:
    """Garante que nunca apareça t.me nem 'comenta QUERO' na narração ou tela."""
    cleaned = re.sub(r"https?://\S*t\.me\S*", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bt\.me/\S*", "", cleaned, flags=re.IGNORECASE)
    cleaned = sanitize_compliance(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def build_voice_script(
    course: dict[str, Any],
    *,
    variant_offset: int = 0,
    voice_ab: bool | None = None,
    use_gemini: bool = False,
) -> dict[str, Any]:
    """Monta roteiro completo de Short (~12–15s) e seleciona voz A/B."""
    num = int(course["curso_num"])
    hook = _deterministic_hook(course, variant_offset=variant_offset)
    if use_gemini:
        hook = _try_gemini_hook(course, hook)
    benefit = _deterministic_benefit(course)
    anchor = _price_anchor(course)
    disclaimer = "O valor promocional pode mudar a qualquer momento."
    cta = f"Procure o número {num} na vitrine, no link do perfil!"

    parts = [
        _guard_video_text(hook),
        _guard_video_text(benefit),
        _guard_video_text(anchor),
        disclaimer,
        cta,
    ]
    full_script = " ".join(p for p in parts if p)
    variant, voice_name = select_voice(course["course_id"], voice_ab=voice_ab)

    return {
        "course_id": course["course_id"],
        "curso_num": num,
        "hook": parts[0],
        "benefit": parts[1],
        "price_anchor": parts[2],
        "disclaimer": disclaimer,
        "cta": cta,
        "script": full_script,
        "voice_variant": variant,
        "voice_name": voice_name,
    }


# ---------------------------------------------------------------------------
# Roteiro orgânico em 3 blocos para TikTok (retenção, zero cara de anúncio)
# Bloco 1 (0-3s): Gancho de utilidade específico do concurso/banca
# Bloco 2 (3-18s): Dica/conteúdo objetivo acionável para a prova
# Bloco 3 (últimos 4-5s): CTA sutil (se comercial) + pergunta para comentário
# ---------------------------------------------------------------------------

BANCA_TIPS = {
    "cebraspe": (
        "Na banca Cebraspe, uma errada anula uma certa. "
        "Treine marcar em branco quando ficar em dúvida real e revise os enunciados clássicos das últimas provas."
    ),
    "fgv": (
        "Na FGV, o segredo é interpretar casos práticos longos sem perder tempo. "
        "Resolva baterias diárias da própria banca e anote os termos que mais se repetem nas pegadinhas."
    ),
    "fcc": (
        "Na banca FCC, letra seca da lei e questões recentes têm peso alto. "
        "Faça revisões curtas por tópico e priorize exercícios comentados dos últimos três anos."
    ),
    "cesgranrio": (
        "Na Cesgranrio, as questões são diretas, mas cobram atenção aos detalhes de cálculo e leitura. "
        "Monte um caderno de erros por assunto e refaça as questões que você errou toda semana."
    ),
}

AREA_TIPS = {
    "policial": (
        "Em concursos policiais, legislação penal e processual derrubam muitos candidatos por falta de revisão. "
        "Intercale leitura seca da lei com questões comentadas todos os dias."
    ),
    "bancaria": (
        "Em concursos bancários, matemática e conhecimentos bancários definem a classificação. "
        "Resolva pelo menos quinze questões por sessão e cronometre seu tempo de prova."
    ),
    "tribunais": (
        "Em tribunais, legislação interna e direito costumam concentrar a maior parte dos pontos. "
        "Revise os artigos mais cobrados em ciclos curtos e treine questões no formato exato da banca."
    ),
    "fiscal & controle": (
        "Na área fiscal, tentar estudar tudo sem prioridade atrasa o avanço no edital. "
        "Foque nos tópicos de maior peso e valide cada capítulo com baterias de questões comentadas."
    ),
    "educacao": (
        "Em concursos de educação, conhecimentos pedagógicos e LDB aparecem em quase todas as provas. "
        "Use mapas mentais para revisão rápida e pratique questões de autores clássicos."
    ),
    "assinaturas & base": (
        "Português e redação são matérias base que decidem vaga em praticamente qualquer concurso. "
        "Treine interpretação e escrita semanalmente em vez de deixar só para a reta final do edital."
    ),
}


def _guard_tiktok_script(text: str) -> str:
    """Remove URLs, t.me, Hotmart, valores em R$ e expressões proibidas da narração TikTok."""
    cleaned = _guard_video_text(text)
    cleaned = re.sub(r"https?://\S+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bhotmart\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"R\$\s*[\d.,]+", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _tiktok_utility_hook(course: dict[str, Any], variant_offset: int = 0) -> str:
    concurso = course["concurso"]
    banca = (course.get("banca") or "").strip()
    banca_norm = strip_accents(banca).lower()
    has_banca = bool(banca) and "todas" not in banca_norm and "definir" not in banca_norm

    if has_banca:
        hooks = [
            f"O erro que mais derruba candidatos na banca {banca}!",
            f"Vai fazer {concurso}? Cuidado com isso na banca {banca}!",
            f"O que mais cai na {banca} para {concurso}!",
        ]
    else:
        hooks = [
            f"O erro que mais trava quem estuda para {concurso}!",
            f"Como destravar seus estudos para {concurso}!",
            f"Ponto de atenção para quem vai prestar {concurso}!",
        ]
    idx = (_stable_index(f"tt_hook:{course['course_id']}", len(hooks)) + variant_offset) % len(hooks)
    return hooks[idx]


def _tiktok_objective_tip(course: dict[str, Any]) -> str:
    banca_norm = strip_accents(course.get("banca", "")).lower()
    for b_key, tip in BANCA_TIPS.items():
        if b_key in banca_norm:
            return tip
    area_norm = strip_accents(course.get("area", "")).lower()
    # A dica da área "base" fala de português: não serve para informática, raciocínio lógico etc.
    concurso_norm = strip_accents(course.get("concurso", "")).lower()
    if area_norm == "assinaturas & base" and not any(k in concurso_norm for k in ("portugues", "redacao", "base")):
        area_norm = ""
    return AREA_TIPS.get(
        area_norm,
        "Evite acumular teoria sem prática: estude um bloco curto, resolva questões da banca e revise seus erros no dia seguinte.",
    )


def build_tiktok_voice_script(
    course: dict[str, Any],
    *,
    post_mode: str = "commercial",
    variant_offset: int = 0,
    voice_ab: bool | None = None,
) -> dict[str, Any]:
    """Monta roteiro orgânico em 3 blocos para TikTok (sem preço, sem Hotmart, sem vitrine)."""
    is_commercial = post_mode != "educational"
    hook = _guard_tiktok_script(_tiktok_utility_hook(course, variant_offset=variant_offset))
    tip = _guard_tiktok_script(_tiktok_objective_tip(course))

    concurso = course["concurso"]
    short_course_name = course["title"].split("—")[0].split("-")[0].strip()

    if is_commercial:
        cta_question = _guard_tiktok_script(
            f"Se quiser seguir um estudo organizado como o {short_course_name}, "
            f"deixei o material recomendado no meu perfil. "
            f"Qual matéria mais trava você em {concurso}? Comenta aqui!"
        )
    else:
        cta_question = _guard_tiktok_script(
            f"Me conta nos comentários: qual matéria mais derruba você nos estudos para {concurso}?"
        )

    full_script = " ".join(p for p in (hook, tip, cta_question) if p)
    variant, voice_name = select_voice(course["course_id"], voice_ab=voice_ab)

    return {
        "course_id": course["course_id"],
        "curso_num": int(course["curso_num"]),
        "post_mode": "commercial" if is_commercial else "educational",
        "is_commercial": is_commercial,
        "hook": hook,
        "tip": tip,
        "cta_question": cta_question,
        "short_course_name": short_course_name,
        "script": full_script,
        "voice_variant": variant,
        "voice_name": voice_name,
    }
