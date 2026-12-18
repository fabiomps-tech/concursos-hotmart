"""Cofre criptografado para o token OAuth do TikTok (`data/tiktok_token.enc`).

Usa `cryptography.fernet.Fernet` com chave derivada de `TIKTOK_VAULT_KEY`.
No GitHub Actions, o workflow abre o cofre antes do disparo e fecha em `trap ... EXIT`
para que `data/tiktok_token.json` nunca seja commitado em texto plano.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from config import TIKTOK_TOKEN_ENC_PATH, TIKTOK_TOKEN_JSON_PATH, get_tiktok_vault_key


def _build_fernet(vault_key: str | None = None) -> Fernet:
    raw = (vault_key if vault_key is not None else get_tiktok_vault_key()).strip()
    if not raw:
        raise RuntimeError("TIKTOK_VAULT_KEY não configurada.")
    # Deriva sempre uma chave Fernet válida de 32 bytes base64-urlsafe
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token_data(
    data: dict[str, Any],
    enc_path: Path | str = TIKTOK_TOKEN_ENC_PATH,
    vault_key: str | None = None,
) -> Path:
    fernet = _build_fernet(vault_key)
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    token = fernet.encrypt(payload)
    target = Path(enc_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(token)
    return target


def decrypt_token_data(
    enc_path: Path | str = TIKTOK_TOKEN_ENC_PATH,
    vault_key: str | None = None,
) -> dict[str, Any]:
    target = Path(enc_path)
    if not target.exists():
        return {}
    fernet = _build_fernet(vault_key)
    raw = fernet.decrypt(target.read_bytes())
    return json.loads(raw.decode("utf-8"))


def open_vault(
    enc_path: Path | str = TIKTOK_TOKEN_ENC_PATH,
    json_path: Path | str = TIKTOK_TOKEN_JSON_PATH,
    vault_key: str | None = None,
) -> bool:
    """Descriptografa `tiktok_token.enc` para `tiktok_token.json`."""
    enc = Path(enc_path)
    if not enc.exists():
        return False
    data = decrypt_token_data(enc, vault_key=vault_key)
    out = Path(json_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def close_vault(
    enc_path: Path | str = TIKTOK_TOKEN_ENC_PATH,
    json_path: Path | str = TIKTOK_TOKEN_JSON_PATH,
    vault_key: str | None = None,
) -> bool:
    """Re-criptografa `tiktok_token.json` para `tiktok_token.enc` e remove o JSON em texto plano."""
    plain = Path(json_path)
    if not plain.exists():
        return False
    try:
        data = json.loads(plain.read_text(encoding="utf-8"))
        encrypt_token_data(data, enc_path=enc_path, vault_key=vault_key)
    finally:
        plain.unlink(missing_ok=True)
    return True


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Gerencia o cofre de token do TikTok.")
    parser.add_argument("action", choices=["open", "close"])
    args = parser.parse_args()
    if args.action == "open":
        opened = open_vault()
        print("Cofre TikTok aberto." if opened else "Cofre TikTok ausente (nada para abrir).")
    else:
        closed = close_vault()
        print("Cofre TikTok fechado e JSON removido." if closed else "Nada para fechar.")
