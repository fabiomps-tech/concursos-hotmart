"""CLI de conferência de preço e encerramento de inscrições para Shorts agendados.

Comandos:
- `listar --horas 4`: lista Shorts agendados para ir ao ar nas próximas N horas.
- `conferir <course_id> --preco-atual X` (ou `--encerrado`): se subiu >5% ou encerrou,
  marca `cancelar` em `data/cancelar_shorts.json` e libera o limite diário / horário.
- `confirmar <course_id>`: confirma que o vídeo foi colocado como Privado no YouTube.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import BRT, CANCELAR_SHORTS_PATH, SOCIAL_LOG_PATH
from database import Database
from youtube_client import load_social_log, save_social_log


def load_cancellations(path: Path | str = CANCELAR_SHORTS_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cancellations(data: dict[str, Any], path: Path | str = CANCELAR_SHORTS_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def list_upcoming_shorts(
    hours: float = 4.0,
    *,
    log_path: Path | str = SOCIAL_LOG_PATH,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    now = now_utc or datetime.now(timezone.utc)
    horizon = now + timedelta(hours=hours)
    upcoming: list[dict[str, Any]] = []

    for item in load_social_log(log_path):
        if item.get("platform") != "youtube" or item.get("cancelled"):
            continue
        sched = item.get("scheduled_for") or ""
        if not sched:
            continue
        try:
            dt = datetime.fromisoformat(sched.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            continue
        if now <= dt <= horizon:
            upcoming.append(item)

    upcoming.sort(key=lambda x: x.get("scheduled_for", ""))
    return upcoming


def check_course_price(
    course_id: str,
    *,
    preco_atual: float | None = None,
    encerrado: bool = False,
    log_path: Path | str = SOCIAL_LOG_PATH,
    cancel_path: Path | str = CANCELAR_SHORTS_PATH,
    db: Database | None = None,
) -> dict[str, Any]:
    """Avalia se o Short deve ser cancelado (aumento >5% ou inscrições encerradas)."""
    entries = load_social_log(log_path)
    target = None
    for item in reversed(entries):
        if item.get("course_id") == course_id and item.get("platform") == "youtube" and not item.get("cancelled"):
            target = item
            break

    if target is None:
        return {"course_id": course_id, "action": "not_found"}

    video_price = target.get("price")
    should_cancel = False
    reason = "ok"

    if encerrado:
        should_cancel = True
        reason = "inscricoes_encerradas"
    elif preco_atual is not None and video_price is not None and video_price > 0:
        pct_increase = ((preco_atual - float(video_price)) / float(video_price)) * 100.0
        if pct_increase > 5.0:
            should_cancel = True
            reason = f"preco_subiu_{pct_increase:.1f}pct"

    if not should_cancel:
        return {
            "course_id": course_id,
            "action": "manter",
            "video_price": video_price,
            "preco_atual": preco_atual,
        }

    # Marca cancelado no social_log (libera limite diário e horário!)
    target["cancelled"] = True
    target["cancelled_reason"] = reason
    save_social_log(entries, log_path)

    if db is not None:
        db.mark_video_cancelled(course_id, platform="youtube")

    cancellations = load_cancellations(cancel_path)
    cancellations[course_id] = {
        "course_id": course_id,
        "video_id": target.get("video_id", ""),
        "status": "cancelar",
        "reason": reason,
        "video_price": video_price,
        "preco_atual": preco_atual,
        "marked_at": datetime.now(BRT).isoformat(),
    }
    save_cancellations(cancellations, cancel_path)

    return {
        "course_id": course_id,
        "action": "cancelar",
        "reason": reason,
        "video_id": target.get("video_id", ""),
    }


def confirm_private(
    course_id: str,
    *,
    cancel_path: Path | str = CANCELAR_SHORTS_PATH,
) -> dict[str, Any]:
    cancellations = load_cancellations(cancel_path)
    if course_id not in cancellations:
        return {"course_id": course_id, "status": "not_found"}
    cancellations[course_id]["status"] = "confirmado_privado"
    cancellations[course_id]["confirmed_at"] = datetime.now(BRT).isoformat()
    save_cancellations(cancellations, cancel_path)
    return cancellations[course_id]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Auditoria de preço/inscrições de Shorts agendados.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("listar", help="Lista Shorts agendados nas próximas N horas.")
    p_list.add_argument("--horas", type=float, default=4.0)

    p_check = sub.add_parser("conferir", help="Confere preço atual ou encerramento de um curso.")
    p_check.add_argument("course_id")
    p_check.add_argument("--preco-atual", type=float, default=None)
    p_check.add_argument("--encerrado", action="store_true")

    p_conf = sub.add_parser("confirmar", help="Confirma que o vídeo foi colocado como Privado.")
    p_conf.add_argument("course_id")

    args = parser.parse_args(argv)
    if args.cmd == "listar":
        items = list_upcoming_shorts(hours=args.horas)
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "conferir":
        db = Database()
        res = check_course_price(
            args.course_id,
            preco_atual=args.preco_atual,
            encerrado=args.encerrado,
            db=db,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "confirmar":
        res = confirm_private(args.course_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
