"""Gerenciador de perfil persistente dedicado do Chrome para TikTok Studio local.

- Perfil isolado em `%LOCALAPPDATA%\\vitrine-concursos-tiktok-chrome` (fora do git),
  sem conflitar com o Google Chrome pessoal aberto.
- Modo `--login`: abre o `chrome.exe` NORMAL via `subprocess` (SEM Playwright/CDP),
  evitando travamento do TikTok em `debugger;` durante o login manual.
- Modo Playwright: `launch_persistent_context(channel="chrome", ...)` com locale pt-BR
  e detecção de `/login` ou CAPTCHA (nunca tenta burlar CAPTCHA).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

TIKTOK_UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload"
PROFILE_DIR_NAME = "vitrine-concursos-tiktok-chrome"

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


def get_profile_dir() -> Path:
    """Retorna o diretório de perfil persistente dedicado em %LOCALAPPDATA%."""
    override = os.getenv("TIKTOK_CHROME_PROFILE", "").strip()
    if override:
        path = Path(override)
    else:
        local_app_data = os.getenv("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        path = base / PROFILE_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def find_chrome_exe() -> str:
    """Localiza o executável do Google Chrome no Windows."""
    env_chrome = os.getenv("CHROME_EXE", "").strip()
    if env_chrome and Path(env_chrome).exists():
        return env_chrome

    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate

    local_app = os.getenv("LOCALAPPDATA", "").strip()
    if local_app:
        user_chrome = Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if user_chrome.exists():
            return str(user_chrome)

    found = shutil.which("chrome") or shutil.which("chrome.exe")
    if found:
        return found

    raise FileNotFoundError(
        "Google Chrome (chrome.exe) não encontrado. Instale o Chrome ou defina CHROME_EXE."
    )


def open_chrome_for_manual_login(url: str = TIKTOK_UPLOAD_URL) -> subprocess.Popen:
    """Abre o chrome.exe NORMAL (sem Playwright/CDP) no perfil dedicado para login manual."""
    chrome_exe = find_chrome_exe()
    profile_dir = get_profile_dir()
    cmd = [
        chrome_exe,
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ]
    print(f"[browser_local] Abrindo Chrome normal em perfil dedicado: {profile_dir}")
    print("[browser_local] Faça login no TikTok Studio (@vitrineconcursos) e FECHE a janela do Chrome ao terminar.")
    return subprocess.Popen(cmd)


def detect_login_or_captcha(page) -> str | None:
    """Detecta se a página caiu em /login ou exibiu CAPTCHA/verificação humana.

    Nunca tenta resolver ou burlar CAPTCHA — apenas retorna o motivo para interromper.
    """
    current_url = (page.url or "").lower()
    if "/login" in current_url or "signin" in current_url:
        return f"login_required ({page.url})"

    captcha_selectors = (
        "#captcha-verify-image",
        ".captcha_verify_container",
        "[id*='captcha']",
        "[class*='captcha-verify']",
        "iframe[src*='captcha']",
        "text=/Drag the slider|Arraste o controle|Verify to continue|Verifique para continuar/i",
    )
    for sel in captcha_selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                return f"captcha_detected ({sel})"
        except Exception:
            continue
    return None


@contextmanager
def open_tiktok_context(headless: bool = False) -> Iterator[tuple]:
    """Abre contexto persistente do Chrome via Playwright (channel='chrome', pt-BR, BRT)."""
    from playwright.sync_api import sync_playwright

    profile_dir = get_profile_dir()
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel="chrome",
            headless=headless,
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 900},
            ignore_default_args=["--enable-automation"],
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            yield context, page
        finally:
            context.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Gerencia o perfil dedicado do Chrome para TikTok Studio.")
    parser.add_argument("--login", action="store_true", help="Abre Chrome normal para login manual.")
    args = parser.parse_args()
    if args.login:
        proc = open_chrome_for_manual_login()
        proc.wait()
    else:
        print(f"Perfil dedicado: {get_profile_dir()}")
        print(f"Chrome: {find_chrome_exe()}")
