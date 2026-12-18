"""Ponto de entrada CLI do ecossistema autônomo de concursos (Hotmart)."""

from __future__ import annotations

import argparse
import json
import sys

from agent import run_deals_update, run_publish_shorts, sync_queue_to_db
from database import Database
from site_builder import build_site


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ecossistema autônomo de cursos para concursos públicos (Hotmart)."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Sincroniza cursos_fila.json, gera vitrine, faz deploy Pages e notifica canais.",
    )
    parser.add_argument(
        "--publish-shorts",
        type=int,
        default=0,
        metavar="N",
        help="Renderiza e publica até N Shorts (garantindo vitrine atualizada antes).",
    )
    parser.add_argument(
        "--build-site",
        action="store_true",
        help="Apenas sincroniza fila e gera a vitrine estática em dist/.",
    )
    parser.add_argument(
        "--skip-deploy",
        action="store_true",
        help="Não envia para Cloudflare Pages mesmo se credenciais estiverem configuradas.",
    )
    parser.add_argument(
        "--skip-youtube",
        action="store_true",
        help="Renderiza Shorts e gera pastas prontas sem subir para o YouTube.",
    )
    parser.add_argument(
        "--offline-mock",
        action="store_true",
        help="Usa áudio silencioso local para testar renderização sem rede.",
    )

    args = parser.parse_args(argv)
    db = Database()

    if args.build_site:
        sync_res = sync_queue_to_db(db)
        site_res = build_site(db)
        print(json.dumps({"sync": sync_res["total_queue"], "site": site_res}, ensure_ascii=False, indent=2))
        return 0

    if args.once:
        res = run_deals_update(db, deploy=not args.skip_deploy)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.publish_shorts > 0:
        res = run_publish_shorts(
            db,
            limit=args.publish_shorts,
            offline_mock=args.offline_mock,
            skip_youtube_upload=args.skip_youtube,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
