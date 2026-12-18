"""Configuração centralizada do ecossistema de concursos (Hotmart).

Todas as chaves e tokens são lidos exclusivamente de variáveis de ambiente
com `.strip()` obrigatório para remover espaços e quebras de linha.
"""

from __future__ import annotations

import os
from datetime import timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DIST_DIR = BASE_DIR / "dist"
OUTPUT_DIR = BASE_DIR / "output"

FILA_PATH = DATA_DIR / "cursos_fila.json"
DB_PATH = DATA_DIR / "cursos.db"
SOCIAL_LOG_PATH = DATA_DIR / "social_log.json"
LONG_VIDEOS_LOG_PATH = DATA_DIR / "long_videos_log.json"
YOUTUBE_PAUSED_PATH = DATA_DIR / "youtube_paused.json"
CANCELAR_SHORTS_PATH = DATA_DIR / "cancelar_shorts.json"
TIKTOK_TOKEN_ENC_PATH = DATA_DIR / "tiktok_token.enc"
TIKTOK_TOKEN_JSON_PATH = DATA_DIR / "tiktok_token.json"
YOUTUBE_VIEWS_PATH = DATA_DIR / "youtube_views.json"
TIKTOK_VIEWS_PATH = DATA_DIR / "tiktok_views.json"
VITRINE_CLICKS_PATH = DATA_DIR / "vitrine_clicks.json"
METRICS_SUMMARY_PATH = DATA_DIR / "metrics_summary.json"
METRICS_HISTORY_PATH = DATA_DIR / "metrics_history.json"

try:
    BRT = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:
    BRT = timezone(timedelta(hours=-3))

# Aviso legal obrigatório (sem data/hora) — CDC art. 37, CONAR e regras Hotmart
PRICE_DISCLAIMER = (
    "⏳ Condição promocional por tempo limitado — o valor pode mudar a qualquer "
    "momento. Confira o preço atual e as parcelas no link."
)

# 6 horários de pico BRT para agendamento de Shorts no YouTube
YOUTUBE_PEAK_SLOTS_BRT: tuple[str, ...] = (
    "11:30",
    "13:30",
    "16:30",
    "18:30",
    "20:00",
    "21:30",
)

# 9 áreas oficiais da vitrine
AREAS_OFICIAIS: tuple[str, ...] = (
    "Policial",
    "Bancária",
    "Tribunais",
    "Fiscal & Controle",
    "Administrativa",
    "Saúde",
    "Educação",
    "Militar",
    "Assinaturas & Base",
)


def env(name: str, default: str = "") -> str:
    """Lê variável de ambiente sempre aplicando .strip()."""
    val = os.getenv(name)
    if val is None:
        return default.strip()
    return val.strip()


def env_int(name: str, default: int) -> int:
    raw = env(name, str(default))
    try:
        return int(raw)
    except ValueError:
        return default


def env_bool(name: str, default: bool = False) -> bool:
    raw = env(name, "on" if default else "off").lower()
    return raw in {"1", "true", "yes", "on", "sim"}


# --- Vitrine / Marca ---
def get_site_name() -> str:
    return env("SITE_NAME", "Vitrine Concursos")


def get_site_url() -> str:
    return env("SITE_URL", "https://vitrine-concursos.pages.dev").rstrip("/")


def get_affiliate_disclosure() -> str:
    return env(
        "AFFILIATE_DISCLOSURE",
        (
            "Transparência (#publi): participamos do programa de afiliados da Hotmart. "
            "Ao adquirir um curso pelos links desta vitrine, podemos receber comissão "
            "sem nenhum custo adicional para você."
        ),
    )


def get_channel_invite_link() -> str:
    return env("CHANNEL_INVITE_LINK", "https://t.me/vitrineconcursos")


# --- Cloudflare ---
def get_cf_account_id() -> str:
    return env("CF_ACCOUNT_ID")


def get_cf_api_token() -> str:
    return env("CF_API_TOKEN")


def get_cf_pages_project() -> str:
    return env("CF_PAGES_PROJECT", "vitrine-concursos")


def get_click_tracker_url() -> str:
    return env("CLICK_TRACKER_URL").rstrip("/")


def get_click_tracker_token() -> str:
    return env("CLICK_TRACKER_TOKEN")


# --- Voz / IA Opcional ---
def is_voice_ab_enabled() -> bool:
    return env_bool("VOICE_AB", True)


def get_gemini_api_key() -> str:
    return env("GEMINI_API_KEY")


def get_gemini_model() -> str:
    return env("GEMINI_MODEL", "gemini-2.0-flash-lite")


# --- Redes Sociais ---
def get_yt_client_id() -> str:
    return env("YT_CLIENT_ID")


def get_yt_client_secret() -> str:
    return env("YT_CLIENT_SECRET")


def get_yt_refresh_token() -> str:
    return env("YT_REFRESH_TOKEN")


def get_yt_channel_id() -> str:
    return env("YT_CHANNEL_ID")


def get_max_youtube_per_day() -> int:
    return env_int("MAX_YOUTUBE_PER_DAY", 6)


def is_tiktok_drafts_enabled() -> bool:
    return env_bool("TIKTOK_API_DRAFTS", False)


def get_tiktok_client_key() -> str:
    return env("TIKTOK_CLIENT_KEY")


def get_tiktok_client_secret() -> str:
    return env("TIKTOK_CLIENT_SECRET")


def get_tiktok_vault_key() -> str:
    return env("TIKTOK_VAULT_KEY")


def get_ig_access_token() -> str:
    return env("IG_ACCESS_TOKEN")


def get_ig_user_id() -> str:
    return env("IG_USER_ID")


def get_max_instagram_per_day() -> int:
    return env_int("MAX_INSTAGRAM_PER_DAY", 3)


def get_telegram_bot_token() -> str:
    return env("TELEGRAM_BOT_TOKEN")


def get_telegram_chat_id() -> str:
    return env("TELEGRAM_CHAT_ID")


def get_bluesky_handle() -> str:
    return env("BLUESKY_HANDLE")


def get_bluesky_app_password() -> str:
    return env("BLUESKY_APP_PASSWORD")


# --- Operação / Janelas ---
def get_repeat_window_days() -> int:
    return env_int("REPEAT_WINDOW_DAYS", 14)


def get_evergreen_cooldown_days() -> int:
    return env_int("EVERGREEN_COOLDOWN_DAYS", 14)


def get_stale_queue_max_days() -> int:
    return env_int("STALE_QUEUE_MAX_DAYS", 5)


def get_github_token() -> str:
    return env("GITHUB_TOKEN")


def get_github_repository() -> str:
    return env("GITHUB_REPOSITORY")
