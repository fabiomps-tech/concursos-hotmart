"""Leitura e normalização da fila append-only (`data/cursos_fila.json`).

Regra crítica:
- Novos cursos devem sempre ser acrescentados no FINAL de `data/cursos_fila.json`,
  pois `curso_num` (= índice + 1) e `course_id` (= `curso_{curso_num}`) dependem
  da posição fixa na lista.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from affiliate import extract_hotmart_code
from config import FILA_PATH


def strip_accents(text: str) -> str:
    """Remove acentos e normaliza espaços."""
    normalized = unicodedata.normalize("NFKD", str(text or ""))
    no_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_marks).strip()


def slugify(text: str) -> str:
    """Gera slug URL-safe minúsculo sem acentos."""
    clean = strip_accents(text).lower()
    clean = re.sub(r"[^a-z0-9]+", "-", clean).strip("-")
    return clean or "item"


def title_fingerprint(title: str, words: int = 5) -> str:
    """Retorna as `words` primeiras palavras normalizadas (sem acento) do título.

    Usado pela trava anti-duplicata junto com o código do hotlink Hotmart.
    """
    clean = strip_accents(title).lower()
    tokens = re.findall(r"[a-z0-9]+", clean)
    return " ".join(tokens[:words])


def _parse_optional_price(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
        return round(num, 2) if num > 0 else None
    except (TypeError, ValueError):
        return None


STATUS_SEM_EDITAL = "Estudo contínuo"


def _normalize_status_edital(status: Any, banca: Any) -> str:
    """Curso que serve para todas as bancas não tem edital próprio: nunca anuncia 'Edital Aberto'."""
    status_txt = str(status or "").strip() or "Previsto"
    if "todas" in strip_accents(str(banca or "")).lower():
        return STATUS_SEM_EDITAL
    return status_txt


def load_queue(fila_path: Path | str = FILA_PATH) -> list[dict[str, Any]]:
    """Carrega e enriquece os cursos de `data/cursos_fila.json` com `curso_num` fixo."""
    path = Path(fila_path)
    if not path.exists():
        return []

    raw_items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        raise ValueError("data/cursos_fila.json deve conter uma lista JSON.")

    courses: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        curso_num = idx + 1
        course_id = f"curso_{curso_num}"
        title = str(item.get("title", "")).strip()
        concurso = str(item.get("concurso", "")).strip()
        hotmart_url = str(item.get("hotmart_url", "")).strip()
        if not title or not concurso or not hotmart_url:
            raise ValueError(
                f"Curso na posição {curso_num} precisa de title, concurso e hotmart_url."
            )

        slug = f"{slugify(concurso)}-{curso_num}"
        price = _parse_optional_price(item.get("price"))
        original_price = _parse_optional_price(item.get("original_price"))
        if price is not None and original_price is not None and original_price <= price:
            original_price = None

        courses.append(
            {
                "course_id": course_id,
                "curso_num": curso_num,
                "slug": slug,
                "title": title,
                "concurso": concurso,
                "area": str(item.get("area", "Administrativa")).strip() or "Administrativa",
                "banca": str(item.get("banca", "")).strip(),
                "status_edital": _normalize_status_edital(item.get("status_edital"), item.get("banca")),
                "produtor": str(item.get("produtor", "")).strip(),
                "price": price,
                "original_price": original_price,
                "installments": str(item.get("installments", "")).strip(),
                "garantia_dias": int(item.get("garantia_dias", 7) or 7),
                "beneficio_curto": str(item.get("beneficio_curto", "")).strip(),
                "hotmart_url": hotmart_url,
                "hotmart_code": extract_hotmart_code(hotmart_url),
                "image_url": str(item.get("image_url", "")).strip(),
                "image_credit": str(item.get("image_credit", "")).strip(),
                "evergreen": bool(item.get("evergreen", False)),
                "added_at": str(item.get("added_at", "")).strip(),
            }
        )
    return courses
