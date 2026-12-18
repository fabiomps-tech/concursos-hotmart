"""Upload da vitrine estática (`dist/`) para Cloudflare Pages via API oficial.

Usa Direct Upload API da Cloudflare (sem depender de Node/Wrangler no runner Python).
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Any

import requests

from config import DIST_DIR, get_cf_account_id, get_cf_api_token, get_cf_pages_project

CF_API_BASE = "https://api.cloudflare.com/client/v4"


def _file_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:32]


def collect_dist_files(dist_dir: Path | str = DIST_DIR) -> list[dict[str, Any]]:
    """Coleta todos os arquivos de `dist/` com rota relativa, hash e conteúdo."""
    root = Path(dist_dir)
    if not root.exists():
        raise FileNotFoundError(f"Diretório de build não encontrado: {root}")

    files: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = "/" + path.relative_to(root).as_posix()
        raw = path.read_bytes()
        ctype, _ = mimetypes.guess_type(path.name)
        files.append(
            {
                "route": rel,
                "hash": _file_hash(raw),
                "content": raw,
                "content_type": ctype or "application/octet-stream",
            }
        )
    return files


def deploy_to_cloudflare_pages(
    dist_dir: Path | str = DIST_DIR,
    account_id: str | None = None,
    api_token: str | None = None,
    project_name: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Publica `dist_dir` no Cloudflare Pages via Direct Upload API."""
    acc = (account_id if account_id is not None else get_cf_account_id()).strip()
    tok = (api_token if api_token is not None else get_cf_api_token()).strip()
    proj = (project_name if project_name is not None else get_cf_pages_project()).strip()

    files = collect_dist_files(dist_dir)
    manifest = {f["route"]: f["hash"] for f in files}

    if dry_run:
        return {
            "dry_run": True,
            "project": proj,
            "files_count": len(files),
            "manifest": manifest,
        }

    if not acc or not tok or not proj:
        raise RuntimeError(
            "CF_ACCOUNT_ID, CF_API_TOKEN e CF_PAGES_PROJECT são obrigatórios para deploy no Cloudflare Pages."
        )

    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Obter JWT temporário de upload
    token_resp = requests.get(
        f"{CF_API_BASE}/accounts/{acc}/pages/projects/{proj}/upload-token",
        headers=headers,
        timeout=30,
    )
    token_resp.raise_for_status()
    upload_jwt = token_resp.json()["result"]["jwt"]
    jwt_headers = {"Authorization": f"Bearer {upload_jwt}", "Content-Type": "application/json"}

    # 2. Verificar quais hashes faltam no Cloudflare
    missing_resp = requests.post(
        f"{CF_API_BASE}/pages/assets/check-missing",
        headers=jwt_headers,
        json={"hashes": list(manifest.values())},
        timeout=30,
    )
    missing_resp.raise_for_status()
    missing_hashes = set(missing_resp.json().get("result", []))

    # 3. Enviar apenas os arquivos ausentes
    if missing_hashes:
        payload = [
            {
                "key": f["hash"],
                "value": base64.b64encode(f["content"]).decode("ascii"),
                "metadata": {"contentType": f["content_type"]},
                "base64": True,
            }
            for f in files
            if f["hash"] in missing_hashes
        ]
        up_resp = requests.post(
            f"{CF_API_BASE}/pages/assets/upload",
            headers=jwt_headers,
            json=payload,
            timeout=60,
        )
        up_resp.raise_for_status()

    # 4. Registrar hashes e criar o deployment
    requests.post(
        f"{CF_API_BASE}/pages/assets/upsert-hashes",
        headers=jwt_headers,
        json={"hashes": list(manifest.values())},
        timeout=30,
    ).raise_for_status()

    dep_resp = requests.post(
        f"{CF_API_BASE}/accounts/{acc}/pages/projects/{proj}/deployments",
        headers=headers,
        files={"manifest": (None, json.dumps(manifest))},
        timeout=60,
    )
    dep_resp.raise_for_status()
    result = dep_resp.json().get("result", {})
    return {
        "dry_run": False,
        "project": proj,
        "files_count": len(files),
        "uploaded_count": len(missing_hashes),
        "deployment_id": result.get("id", ""),
        "url": result.get("url", ""),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Deploy da vitrine no Cloudflare Pages.")
    parser.add_argument("--dist", default=str(DIST_DIR))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    out = deploy_to_cloudflare_pages(dist_dir=args.dist, dry_run=args.dry_run)
    print(json.dumps(out, ensure_ascii=False, indent=2))
