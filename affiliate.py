"""Conversor e rastreador de links da Hotmart.

Reconhece URLs `go.hotmart.com`, `pay.hotmart.com` e `hotmart.com` e injeta
os parâmetros nativos `src=<canal>` e `sck=<identificador>` sem quebrar
query params existentes.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

HOTMART_DOMAINS = (
    "go.hotmart.com",
    "pay.hotmart.com",
    "hotmart.com",
)

VALID_CHANNELS = {
    "vitrine",
    "youtube",
    "tiktok",
    "instagram",
    "telegram",
    "bluesky",
}


def is_hotmart_url(url: str) -> bool:
    """Retorna True se a URL pertencer a um domínio oficial da Hotmart."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in HOTMART_DOMAINS)


def sanitize_param(value: str) -> str:
    """Normaliza valor para uso seguro em `src` e `sck` da Hotmart."""
    text = unicodedata.normalize("NFKD", str(value).strip())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_").lower()
    return text or "geral"


def extract_hotmart_code(url: str) -> str:
    """Extrai o código identificador do hotlink Hotmart para deduplicação.

    Exemplos:
      - https://go.hotmart.com/A12345678B?ap=123 -> a12345678b
      - https://pay.hotmart.com/X98765432Y -> x98765432y
      - https://hotmart.com/pt-br/marketplace/produtos/curso-x/P11223344Q -> p11223344q
    """
    if not url:
        return ""
    parsed = urlparse(url.strip())
    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        return parsed.netloc.lower()
    # Em go.hotmart.com/<CODE> ou pay.hotmart.com/<CODE>, é o primeiro segmento;
    # em hotmart.com/.../produtos/<slug>/<CODE>, é o último segmento.
    host = (parsed.hostname or "").lower()
    if host in {"go.hotmart.com", "pay.hotmart.com"}:
        return segments[0].lower()
    return segments[-1].lower()


def build_hotmart_link(url: str, channel: str, sck: str) -> str:
    """Injeta `src=<channel>` e `sck=<sck>` em URLs da Hotmart preservando query params.

    Se a URL não for da Hotmart, retorna a URL original limpa sem alterá-la.
    """
    cleaned = (url or "").strip()
    if not is_hotmart_url(cleaned):
        return cleaned

    src_val = sanitize_param(channel)
    sck_val = sanitize_param(sck)

    parsed = urlparse(cleaned)
    existing_params = parse_qsl(parsed.query, keep_blank_values=True)
    # Remove src/sck anteriores para substituir de forma limpa preservando a ordem dos demais
    filtered = [(k, v) for (k, v) in existing_params if k.lower() not in {"src", "sck"}]
    filtered.append(("src", src_val))
    filtered.append(("sck", sck_val))

    new_query = urlencode(filtered, doseq=True)
    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            new_query,
            parsed.fragment,
        )
    )


def build_course_hotmart_link(url: str, channel: str, curso_num: int | None = None, slug: str = "") -> str:
    """Atalho padronizado: gera `sck=curso_{n}` (ou slug do concurso se não houver número)."""
    if curso_num is not None and curso_num > 0:
        sck = f"curso_{curso_num}"
    else:
        sck = slug or "curso"
    return build_hotmart_link(url, channel=channel, sck=sck)
