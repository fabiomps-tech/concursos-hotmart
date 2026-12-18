"""Publicação manual de vídeos longos (compilados) no YouTube a partir da branch `media`.

Registra os envios em `data/long_videos_log.json` e respeita a trava `YT_CHANNEL_ID`.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import LONG_VIDEOS_LOG_PATH, PRICE_DISCLAIMER, get_channel_invite_link, get_site_url
from youtube_client import _build_youtube_service, is_youtube_paused, verify_authenticated_channel


def load_long_log(log_path: Path | str = LONG_VIDEOS_LOG_PATH) -> list[dict[str, Any]]:
    path = Path(log_path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def publish_long_video(
    video_path: Path | str,
    title: str,
    description: str = "",
    *,
    privacy: str = "unlisted",
    log_path: Path | str = LONG_VIDEOS_LOG_PATH,
    service: Any | None = None,
) -> dict[str, Any]:
    if is_youtube_paused():
        raise RuntimeError("YouTube pausado em data/youtube_paused.json. Resolva antes de publicar.")

    vpath = Path(video_path)
    if not vpath.exists():
        raise FileNotFoundError(f"Vídeo não encontrado: {vpath}")

    yt = service or _build_youtube_service()
    ok, actual = verify_authenticated_channel(yt)
    if not ok:
        raise RuntimeError(f"Trava de canal acionada: canal autenticado {actual} diverge de YT_CHANNEL_ID.")

    full_desc = (
        f"{description.strip()}\n\n"
        f"🌐 Vitrine completa: {get_site_url()}\n"
        f"📲 Reserva: editais e cursos no Telegram {get_channel_invite_link()}\n\n"
        f"{PRICE_DISCLAIMER}\n"
        "#publi #concursos #concursopublico"
    ).strip()

    body = {
        "snippet": {
            "title": title[:100],
            "description": full_desc,
            "tags": ["concursos", "concursopublico", "edital", "hotmart"],
            "categoryId": "27",
            "defaultLanguage": "pt-BR",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    if service is None:
        from googleapiclient.http import MediaFileUpload

        media = MediaFileUpload(str(vpath), mimetype="video/mp4", resumable=True)
    else:
        media = str(vpath)

    resp = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    video_id = resp.get("id", "")
    entry = {
        "title": title,
        "video_path": str(vpath),
        "video_id": video_id,
        "remote_url": f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
        "privacy": privacy,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    entries = load_long_log(log_path)
    entries.append(entry)
    out = Path(log_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return entry


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Publica vídeo longo compilado no YouTube.")
    parser.add_argument("--video", required=True, help="Caminho do .mp4")
    parser.add_argument("--title", required=True, help="Título do vídeo")
    parser.add_argument("--description", default="", help="Descrição adicional")
    parser.add_argument("--privacy", default="unlisted", choices=["private", "unlisted", "public"])
    args = parser.parse_args()
    result = publish_long_video(args.video, args.title, args.description, privacy=args.privacy)
    print(json.dumps(result, ensure_ascii=False, indent=2))
