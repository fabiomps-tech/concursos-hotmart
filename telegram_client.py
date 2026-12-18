"""Cliente oficial Telegram Bot API para postagens no canal reserva."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import requests

from config import get_site_url, get_telegram_bot_token, get_telegram_chat_id
from copywriter import build_telegram_post


def build_inline_keyboard(course: dict[str, Any], tracked_url: str, vitrine_url: str) -> dict[str, Any]:
    share_text = quote_plus(
        f"Olha esse preparatório pro {course['concurso']} (nº {course['curso_num']}): {vitrine_url}"
    )
    share_url = f"https://t.me/share/url?url={quote_plus(vitrine_url)}&text={share_text}"
    return {
        "inline_keyboard": [
            [{"text": "🎓 Ver Curso / Condição", "url": tracked_url}],
            [
                {"text": "📤 Enviar p/ Amigo", "url": share_url},
                {"text": "🔎 Buscar Outro Concurso", "url": get_site_url()},
            ],
        ]
    }


def post_course_to_telegram(
    course: dict[str, Any],
    *,
    card_path: Path | str | None = None,
    bot_token: str | None = None,
    chat_id: str | None = None,
) -> dict[str, Any]:
    """Envia card + resumo + botões inline para o canal do Telegram."""
    token = (bot_token if bot_token is not None else get_telegram_bot_token()).strip()
    chat = (chat_id if chat_id is not None else get_telegram_chat_id()).strip()
    if not (token and chat):
        return {"status": "skipped", "reason": "TELEGRAM_BOT_TOKEN/CHAT_ID ausentes"}

    post = build_telegram_post(course)
    keyboard = build_inline_keyboard(course, post["tracked_url"], post["vitrine_url"])
    api_base = f"https://api.telegram.org/bot{token}"

    if card_path and Path(card_path).exists():
        with Path(card_path).open("rb") as photo:
            resp = requests.post(
                f"{api_base}/sendPhoto",
                data={
                    "chat_id": chat,
                    "caption": post["text"],
                    "parse_mode": "HTML",
                    "reply_markup": json.dumps(keyboard),
                },
                files={"photo": photo},
                timeout=30,
            )
    else:
        resp = requests.post(
            f"{api_base}/sendMessage",
            json={
                "chat_id": chat,
                "text": post["text"],
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
                "reply_markup": keyboard,
            },
            timeout=30,
        )

    resp.raise_for_status()
    data = resp.json()
    return {
        "status": "posted",
        "platform": "telegram",
        "message_id": data.get("result", {}).get("message_id"),
    }
