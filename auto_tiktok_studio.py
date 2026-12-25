"""Automação local Playwright (Windows, PT-BR, zero tokens de IA) para TikTok Studio.

Flags CLI:
  --login        Abre o Chrome normal no perfil dedicado para login manual.
  --dry-run      Lista os vídeos elegíveis e os horários calculados sem abrir navegador.
  --max N        Limite de vídeos a agendar nesta execução (padrão: 4).
  --headless     Roda em modo headless (padrão: janela visível).
  --fetch-media  Baixa `tiktok_prontos/` da branch órfã `origin/media` (sem deixar nada em stage).
  --push         Commita e envia `data/tiktok_studio_log.json` para `origin/main`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from browser_local import TIKTOK_UPLOAD_URL, detect_login_or_captcha, open_chrome_for_manual_login, open_tiktok_context
from config import BASE_DIR, BRT, OUTPUT_DIR, TIKTOK_VIEWS_PATH
from copywriter import validate_tiktok_caption
from tiktok_studio import (
    TIKTOK_PRONTOS_DIR,
    TIKTOK_STUDIO_LOG_PATH,
    list_eligible_videos,
    next_free_slots,
    registrar,
)

TIKTOK_CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"
DEBUG_DIR = OUTPUT_DIR / "debug_tiktok"


def parse_compact_count(raw: str) -> int:
    """Converte números compactos do TikTok Studio (ex.: '1,2 mil', '3.5K', '420') em int."""
    text = str(raw or "").strip().lower().replace("\xa0", " ")
    if not text:
        return 0
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(mil|k|m|mi)?", text)
    if not m:
        return 0
    num = float(m.group(1).replace(",", "."))
    unit = m.group(2) or ""
    if unit in {"mil", "k"}:
        return int(round(num * 1000))
    if unit in {"m", "mi"}:
        return int(round(num * 1_000_000))
    return int(round(num))


def collect_tiktok_views(page, out_path: Path | str = TIKTOK_VIEWS_PATH) -> dict[str, Any]:
    """Lê visualizações das publicações do TikTok Studio (parser resiliente igual ao Achadinhos)."""
    page.goto(TIKTOK_CONTENT_URL, wait_until="domcontentloaded", timeout=45000)
    for _ in range(8):
        issue = detect_login_or_captcha(page)
        if issue:
            return {"status": "blocked", "reason": issue, "videos": [], "total_views": 0}
        try:
            body = page.locator("body").inner_text(timeout=2000)
            if ("Publicações" in body or "Posts" in body) and ("Visualizações" in body or "Views" in body):
                break
        except Exception:
            pass
        page.wait_for_timeout(1500)
    page.wait_for_timeout(2000)

    issue = detect_login_or_captcha(page)
    if issue:
        return {"status": "blocked", "reason": issue, "videos": [], "total_views": 0}

    data = page.evaluate(
        r"""
        () => {
            const body = document.body.innerText || '';
            const lines = body.split('\n').map(l => l.trim()).filter(Boolean);
            const videos = [];
            for (let i = 0; i < lines.length; i++) {
                // Detecta linhas de data PT-BR/EN tipo "18 de dez, 11:30" ou "Dec 18, 11:30"
                if (/^\d{1,2}\s+de\s+[a-zç]{3,},?\s+\d{2}:\d{2}$/i.test(lines[i]) ||
                    /^[a-z]{3,}\s+\d{1,2},?\s+\d{2}:\d{2}$/i.test(lines[i])) {
                    const title = i > 0 ? lines[i - 1] : '';
                    let views = '0';
                    let likes = '0';
                    let comments = '0';
                    for (let j = i + 1; j < Math.min(i + 8, lines.length); j++) {
                        if (/^\d+(?:[.,]\d+)?\s*(?:mil|k|m|mi)?$/i.test(lines[j])) {
                            views = lines[j];
                            likes = lines[j + 1] || '0';
                            comments = lines[j + 2] || '0';
                            break;
                        }
                    }
                    if (title && !/^\d{2}:\d{2}$/.test(title)) {
                        videos.push({
                            title: Array.from(title).slice(0, 120).join(''),
                            date: lines[i],
                            views,
                            likes,
                            comments,
                        });
                    }
                }
            }
            return videos;
        }
        """
    )

    videos: list[dict[str, Any]] = []
    for r in (data or [])[:30]:
        videos.append(
            {
                "title": r.get("title", ""),
                "date": r.get("date", ""),
                "views": parse_compact_count(str(r.get("views") or "0")),
                "likes": parse_compact_count(str(r.get("likes") or "0")),
            }
        )

    # Fallback para tabela tradicional caso o DOM mude
    if not videos:
        rows = page.evaluate(
            r"""
            () => {
                const out = [];
                const trs = Array.from(document.querySelectorAll('table tbody tr, [role="row"]'));
                for (const row of trs) {
                    const cells = Array.from(row.querySelectorAll('td, [role="cell"]'));
                    if (cells.length < 3) continue;
                    const title = (cells[0].innerText || '').trim().split('\n')[0].slice(0, 120);
                    const nums = cells.slice(1).map(c => (c.innerText || '').trim());
                    if (title) out.push({ title, cols: nums });
                }
                return out;
            }
            """
        )
        for r in rows or []:
            cols = r.get("cols") or []
            views = 0
            for col in cols:
                if re.match(r"^\d+(?:[.,]\d+)?\s*(?:mil|k|m|mi)?$", col.strip(), re.I):
                    views = parse_compact_count(col)
                    break
            videos.append({"title": r.get("title", ""), "views": views})

    payload = {
        "updated_at": datetime.now(BRT).isoformat(),
        "total_views": sum(v["views"] for v in videos),
        "videos": videos,
    }
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload

def _save_debug_screenshot(page, slug: str, etapa: str) -> Path:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    safe_etapa = re.sub(r"[^a-zA-Z0-9_-]+", "_", etapa)
    path = DEBUG_DIR / f"{slug}_{safe_etapa}.png"
    try:
        page.screenshot(path=str(path), full_page=True)
    except Exception:
        pass
    return path


def fetch_media_from_branch() -> None:
    """Baixa `tiktok_prontos/` da branch órfã `origin/media` sem deixar arquivos na staging area."""
    print("[auto_tiktok] Buscando mídia da branch origin/media...")
    subprocess.run(["git", "fetch", "origin", "media"], cwd=str(BASE_DIR), check=False)
    TIKTOK_PRONTOS_DIR.mkdir(parents=True, exist_ok=True)

    # Na branch órfã `media`, os arquivos ficam em `tiktok_prontos/` na raiz da branch
    chk = subprocess.run(
        ["git", "checkout", "FETCH_HEAD", "--", "tiktok_prontos"],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
    )
    if chk.returncode == 0:
        src_dir = BASE_DIR / "tiktok_prontos"
        if src_dir.exists():
            import shutil

            for f in src_dir.iterdir():
                if f.is_file():
                    shutil.copy2(f, TIKTOK_PRONTOS_DIR / f.name)
            shutil.rmtree(src_dir, ignore_errors=True)
        subprocess.run(["git", "reset", "-q", "HEAD", "--", "tiktok_prontos"], cwd=str(BASE_DIR), check=False)
    else:
        # Fallback caso estejam sob `output/tiktok_prontos`
        subprocess.run(
            ["git", "checkout", "FETCH_HEAD", "--", "output/tiktok_prontos"],
            cwd=str(BASE_DIR),
            check=False,
        )

    # Regra obrigatória: nunca deixar vídeos na staging area
    subprocess.run(["git", "reset", "-q", "HEAD", "--", "output"], cwd=str(BASE_DIR), check=False)


def push_log_to_main() -> None:
    """Commita e envia SOMENTE os logs do TikTok Studio para `origin/main`."""
    import os
    import tempfile

    allowed_files = ("data/tiktok_studio_log.json", "data/tiktok_views.json")
    files = [p for p in allowed_files if (BASE_DIR / p).exists()]
    if not files:
        return

    git_env = {**os.environ, "GIT_PAGER": "cat", "GIT_EDITOR": "true", "GIT_SEQUENCE_EDITOR": "true"}
    git_base = ["git", "-c", "core.fscache=false", "-c", "core.trustctime=false"]

    def _run_git(*args: str, check: bool = False, capture: bool = False) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*git_base, *args],
            cwd=str(BASE_DIR),
            env=git_env,
            check=check,
            capture_output=capture,
            text=True,
        )

    def _abort_in_progress() -> None:
        if (BASE_DIR / ".git" / "rebase-merge").exists() or (BASE_DIR / ".git" / "rebase-apply").exists():
            _run_git("rebase", "--abort")
        if (BASE_DIR / ".git" / "MERGE_HEAD").exists():
            _run_git("merge", "--abort")

    # 1. Limpa eventual rebase/merge travado e atualiza cache do indice (Google Drive G:)
    _abort_in_progress()
    _run_git("update-index", "-q", "--refresh")
    _run_git("fetch", "origin", "main")

    # 2. Nunca herda arquivos soltos na staging area nem commita data/cursos.db ou .py
    _run_git("reset", "-q", "HEAD")

    db_path = "data/cursos.db"
    if (BASE_DIR / db_path).exists():
        unmerged = _run_git("diff", "--name-only", "--diff-filter=U", capture=True)
        if db_path in (unmerged.stdout or "").splitlines():
            _run_git("checkout", "HEAD", "--", db_path)
            _run_git("reset", "-q", "HEAD", "--", db_path)
        else:
            db_dirty = _run_git("diff", "--quiet", "--", db_path)
            if db_dirty.returncode != 0:
                _run_git("checkout", "HEAD", "--", db_path)

    # 3. Evita erro de untracked overwrite em data/tiktok_render_state.json caso exista em origin/main
    render_state = "data/tiktok_render_state.json"
    render_full = BASE_DIR / render_state
    if render_full.exists():
        is_tracked = _run_git("ls-files", "--error-unmatch", render_state, capture=True).returncode == 0
        if not is_tracked:
            in_remote = _run_git("cat-file", "-e", f"origin/main:{render_state}", capture=True).returncode == 0
            if in_remote:
                try:
                    backup = Path(tempfile.gettempdir()) / f"tiktok_render_state_bak_{int(time.time())}.json"
                    backup.write_bytes(render_full.read_bytes())
                except Exception:
                    pass
                render_full.unlink(missing_ok=True)

    # 4. Faz stage e commit ESTRITAMENTE dos arquivos permitidos
    _run_git("add", "--", *files, check=True)
    staged_res = _run_git("diff", "--cached", "--name-only", capture=True)
    staged_files = [line.strip() for line in (staged_res.stdout or "").splitlines() if line.strip()]
    for extra in staged_files:
        if extra not in allowed_files:
            _run_git("reset", "-q", "HEAD", "--", extra)

    diff = _run_git("diff", "--cached", "--quiet")
    if diff.returncode != 0:
        _run_git(
            "commit",
            "-m",
            "chore: registra agendamentos e views TikTok Studio [skip ci]",
            check=True,
        )

    # 5. Sincroniza com origin/main e envia (com 1 retentativa em caso de push concorrente do Actions)
    for attempt in range(4):
        _run_git("update-index", "-q", "--refresh")
        pull = _run_git("pull", "--rebase", "--autostash", "origin", "main")
        if pull.returncode != 0:
            # O Google Drive (G:) às vezes marca arquivo recém-gravado como alterado: espera e tenta de novo
            _abort_in_progress()
            if attempt < 3:
                time.sleep(5)
                continue
            raise subprocess.CalledProcessError(pull.returncode, pull.args)

        push = _run_git("push", "origin", "main")
        if push.returncode == 0:
            return
        if attempt < 3:
            time.sleep(2)
            _run_git("fetch", "origin", "main")
            continue
        raise subprocess.CalledProcessError(push.returncode, push.args)


def _dismiss_popups(page) -> None:
    """Fecha popups de boas-vindas/novidade e modais iniciais antes de interagir com a legenda."""
    selectors = (
        "[role='dialog'] button:has-text('Cancelar')",
        ".TUXModal-overlay button:has-text('Cancelar')",
        "[data-floating-ui-portal] button:has-text('Cancelar')",
        "#react-joyride-portal button",
        "button:has-text('Entendi')",
        "button:has-text('Got it')",
        "button:has-text('Pular')",
        "button:has-text('Skip')",
    )
    for _ in range(6):
        clicked = False
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    loc.click(timeout=2000, force=True)
                    page.wait_for_timeout(500)
                    clicked = True
            except Exception:
                continue
        if not clicked:
            # Aguarda um ciclo extra caso o joyride esteja montando assincronamente
            page.wait_for_timeout(600)
            has_joyride = page.locator("#react-joyride-portal button").count() > 0
            if not has_joyride:
                break


def _click_first_visible(page, selectors: tuple[str, ...], timeout_ms: int = 4000) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0:
                loc.wait_for(state="visible", timeout=timeout_ms)
                loc.scroll_into_view_if_needed()
                loc.click(timeout=timeout_ms)
                return True
        except Exception:
            continue
    return False


def _toggle_switch_near_label(page, label_regex: str) -> bool:
    """Ativa um `[role="switch"]` associado ao texto, filtrando estritamente por `[role="switch"]`."""
    try:
        js = """
        (pattern) => {
          const re = new RegExp(pattern, 'i');
          const switches = Array.from(document.querySelectorAll('[role="switch"]'));
          for (const sw of switches) {
            let el = sw.parentElement;
            for (let depth = 0; depth < 6 && el; depth++) {
              if (re.test(el.innerText || '')) {
                const isChecked = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
                if (!isChecked) {
                  sw.scrollIntoView({ block: 'center' });
                  sw.click();
                }
                return { found: true, toggled: !isChecked };
              }
              el = el.parentElement;
            }
          }
          return { found: false, toggled: false };
        }
        """
        res = page.evaluate(js, label_regex)
        return bool(res and res.get("found"))
    except Exception:
        return False


def _set_schedule_date_and_time(page, target_dt: datetime) -> None:
    """Ajusta data e hora nos dropdowns de texto do TikTok Studio em PT-BR."""
    target_brt = target_dt.astimezone(BRT)
    today_brt = datetime.now(BRT).date()

    # 1. Data: se já for o dia alvo, manter; se for outro dia, clicar no dropdown de data e escolher o dia
    if target_brt.date() != today_brt:
        date_dropdown = page.locator(
            "button:has-text(' de '), span:has-text(' de '), [class*='date'] button, [class*='date'] span"
        ).filter(has_text=re.compile(r"\d{1,2}\s+de\s+[a-zç]{3}", re.I)).first
        if date_dropdown.count() > 0 and date_dropdown.is_visible():
            date_dropdown.click(timeout=4000)
            page.wait_for_timeout(500)
            day_str = str(target_brt.day)
            day_cell = page.locator(f"[role='gridcell']:has-text('{day_str}'), span.day:text-is('{day_str}'), div:text-is('{day_str}')").last
            if day_cell.count() > 0 and day_cell.is_visible():
                day_cell.click(timeout=4000)
                page.wait_for_timeout(400)

    # 2. Hora: clicar no dropdown HH:MM, selecionar hora e minuto no popover e clicar fora
    time_re = re.compile(r"^\s*\d{2}:\d{2}\s*$")
    time_btn = page.locator("span, button, div").filter(has_text=time_re).last
    time_btn.scroll_into_view_if_needed()
    time_btn.click(timeout=5000)
    page.wait_for_timeout(500)

    hh_str = f"{target_brt.hour:02d}"
    mm_str = f"{target_brt.minute:02d}"

    # Seleciona coluna de horas (primeira lista) e coluna de minutos (segunda lista)
    selected_via_js = page.evaluate(
        """
        ([hh, mm]) => {
          const lists = Array.from(document.querySelectorAll('.tiktok-timepicker-option-list, [class*="timepicker"] ul, [class*="time-picker"] ul, [role="listbox"]'));
          if (lists.length >= 2) {
            const pick = (container, val) => {
              const opts = Array.from(container.querySelectorAll('span, li, div, button'));
              const match = opts.find(el => (el.textContent || '').trim() === val);
              if (match) { match.scrollIntoView({ block: 'center' }); match.click(); return true; }
              return false;
            };
            const okH = pick(lists[0], hh);
            const okM = pick(lists[1], mm);
            return okH && okM;
          }
          return false;
        }
        """,
        [hh_str, mm_str],
    )
    if not selected_via_js:
        # Fallback por texto exato no popover
        h_loc = page.locator(f"span:text-is('{hh_str}'), li:text-is('{hh_str}')").first
        if h_loc.count() > 0:
            h_loc.scroll_into_view_if_needed()
            h_loc.click(timeout=3000)
            page.wait_for_timeout(300)
        m_loc = page.locator(f"span:text-is('{mm_str}'), li:text-is('{mm_str}')").last
        if m_loc.count() > 0:
            m_loc.scroll_into_view_if_needed()
            m_loc.click(timeout=3000)
            page.wait_for_timeout(300)

    # Clica em área neutra (nunca no logo do topo esquerdo!) para fechar o popover
    page.keyboard.press("Escape")
    page.mouse.click(700, 120)
    page.wait_for_timeout(400)


def schedule_single_video(page, item: dict[str, Any], target_dt: datetime, *, publish_now: bool = False) -> dict[str, Any]:
    """Executa o fluxo completo (a..l) no TikTok Studio para 1 vídeo."""
    slug = item["slug"]
    # Trava de qualidade antes de publicar: bloqueia se houver URL, t.me, Hotmart ou R$
    violations = validate_tiktok_caption(item.get("caption", ""))
    if violations:
        return {
            "status": "blocked_caption_quality",
            "slug": slug,
            "violations": violations,
            "error": f"Legenda bloqueada pela trava de qualidade TikTok: {violations}",
        }

    stage = "01_open_upload"
    try:
        # a) Abrir upload e aguardar até 5s verificando redirecionamento /login ou input[type="file"]
        page.goto(TIKTOK_UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
        file_input = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            issue = detect_login_or_captcha(page)
            if issue:
                _save_debug_screenshot(page, slug, "blocked_" + issue.split()[0])
                return {"status": "blocked", "slug": slug, "reason": issue}
            loc = page.locator('input[type="file"]').first
            if loc.count() > 0:
                file_input = loc
                break
            page.wait_for_timeout(300)

        if file_input is None:
            # Aguarda mais um pouco se a SPA ainda estiver montando
            file_input = page.locator('input[type="file"]').first
            file_input.wait_for(state="attached", timeout=15000)

        issue = detect_login_or_captcha(page)
        if issue:
            _save_debug_screenshot(page, slug, "blocked_post_load")
            return {"status": "blocked", "slug": slug, "reason": issue}

        # b) Enviar .mp4 e aguardar editor de legenda ficar visível
        stage = "02_upload_file"
        file_input.set_input_files(item["video_path"])
        editor = page.locator('.public-DraftEditor-content, [contenteditable="true"]').first
        editor.wait_for(state="visible", timeout=60000)
        page.wait_for_timeout(1200)

        # c) Fechar popups de boas-vindas/novidade
        stage = "03_dismiss_popups"
        _dismiss_popups(page)

        # d) Clicar no editor, selecionar tudo, apagar, colar legenda e Escape
        stage = "04_fill_caption"
        for tentativa in range(4):  # com internet lenta, a tela demora a aceitar o clique
            try:
                editor.click(timeout=15000)
                break
            except Exception:
                if tentativa == 3:
                    raise
                _dismiss_popups(page)
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.wait_for_timeout(200)
        page.keyboard.insert_text(item["caption"])
        page.wait_for_timeout(400)
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

        # e) Clicar em "Exibir mais" (fallback: "Mostrar mais" / "Show more")
        stage = "05_show_more"
        _click_first_visible(
            page,
            (
                "button:has-text('Exibir mais')",
                "span:has-text('Exibir mais')",
                "button:has-text('Mostrar mais')",
                "span:has-text('Mostrar mais')",
                "button:has-text('Show more')",
            ),
            timeout_ms=3000,
        )
        page.wait_for_timeout(500)

        # f) Marcações adequadas ao tipo de vídeo:
        # - "Conteúdo gerado por IA" sempre (narração edge-tts)
        # - "Divulgue o conteúdo da publicação" -> "Conteúdo de marca" SOMENTE se comercial
        stage = "06_disclosures"
        _toggle_switch_near_label(page, r"Conte[úu]do gerado por IA|AI-generated content")
        page.wait_for_timeout(300)
        if False and item.get("is_commercial", True):  # desativado: #publi vai na legenda, sem toggle Conteudo de marca
            if _toggle_switch_near_label(page, r"Divulgue o conte[úu]do|Disclose video content"):
                page.wait_for_timeout(400)
                _click_first_visible(
                    page,
                    (
                        "label:has-text('Conteúdo de marca')",
                        "span:has-text('Conteúdo de marca')",
                        "label:has-text('Branded content')",
                    ),
                    timeout_ms=2500,
                )

        if publish_now:
            # g) Publicacao imediata: garante "Agora" selecionado em "Quando publicar"
            stage = "07_select_now"
            _click_first_visible(
                page,
                (
                    "label:has-text('Agora')",
                    "span:text-is('Agora')",
                    "label:has-text('Now')",
                ),
                timeout_ms=2500,
            )
            page.wait_for_timeout(400)
        else:
            # g) Em "Quando publicar", clicar em "Programar" (fallback: "Agendar" / "Schedule")
            stage = "07_select_schedule"
            ok_sched = _click_first_visible(
                page,
                (
                    "label:has-text('Programar')",
                    "span:text-is('Programar')",
                    "label:has-text('Agendar')",
                    "span:text-is('Agendar')",
                    "label:has-text('Schedule')",
                ),
                timeout_ms=5000,
            )
            if not ok_sched:
                raise RuntimeError("Não encontrou a opção Programar/Agendar em 'Quando publicar'.")
            page.wait_for_timeout(600)

            # Modal de primeira vez: "Permitir que o vídeo seja salvo para publicação agendada?"
            _click_first_visible(
                page,
                (
                    "[role='dialog'] button:has-text('Permitir')",
                    ".TUXModal-overlay button:has-text('Permitir')",
                    "button:has-text('Permitir')",
                    "button:has-text('Allow')",
                ),
                timeout_ms=2500,
            )
            page.wait_for_timeout(600)

            # h) Ajustar data e hora (dropdowns de texto PT-BR)
            stage = "08_set_datetime"
            _set_schedule_date_and_time(page, target_dt)

        # i) Clicar no botão final ("Publicar" se --agora, senão "Agendar" / "Programar")
        stage = "09_click_submit"
        submit = page.locator('button[data-e2e="post_video_button"]').first
        if submit.count() == 0:
            if publish_now:
                submit = page.locator("button:has-text('Publicar'), button:has-text('Post')").last
            else:
                submit = page.locator("button:has-text('Programar'), button:has-text('Agendar'), button:has-text('Schedule')").last
        submit.scroll_into_view_if_needed()
        submit.click(timeout=10000)
        page.wait_for_timeout(1500)

        # j) Se abrir modal "Continuar publicando?", clicar em "Publicar agora" / "Continuar"
        stage = "10_confirm_modal"
        _click_first_visible(
            page,
            (
                "button:has-text('Publicar agora')",
                "button:has-text('Post now')",
                "button:has-text('Continuar')",
                "button:has-text('Agendar mesmo assim')",
            ),
            timeout_ms=4000,
        )

        # k) Aguardar confirmação na tela ou redirecionamento para /content
        stage = "11_wait_confirmation"
        confirmed = False
        conf_deadline = time.monotonic() + 25.0
        while time.monotonic() < conf_deadline:
            issue = detect_login_or_captcha(page)
            if issue:
                _save_debug_screenshot(page, slug, "captcha_after_submit")
                return {"status": "blocked", "slug": slug, "reason": issue}
            if "/content" in (page.url or "").lower():
                confirmed = True
                break
            toast = page.locator(
                "text=/publicad|agendad|programad|posted|scheduled|Vídeo enviado|Your video has been/i"
            ).first
            if toast.count() > 0 and toast.is_visible():
                confirmed = True
                break
            page.wait_for_timeout(500)

        if not confirmed:
            raise RuntimeError("Tempo esgotado aguardando confirmação de agendamento ou /content.")

        # Só registra no log após confirmação real!
        entry = registrar(
            slug,
            target_dt,
            video_path=item["video_path"],
            post_mode=item.get("post_mode", "commercial"),
        )
        return {"status": "published" if publish_now else "scheduled", **entry}

    except Exception as exc:
        shot = _save_debug_screenshot(page, slug, stage)
        return {
            "status": "error",
            "slug": slug,
            "stage": stage,
            "error": str(exc),
            "screenshot": str(shot),
        }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    def _safe_print_json(payload: dict[str, Any]) -> None:
        try:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        except UnicodeEncodeError:
            print(json.dumps(payload, ensure_ascii=True, indent=2))

    parser = argparse.ArgumentParser(description="Automação local Playwright para agendamento no TikTok Studio.")
    parser.add_argument("--login", action="store_true", help="Abre Chrome normal no perfil dedicado para login manual.")
    parser.add_argument("--dry-run", action="store_true", help="Apenas lista vídeos elegíveis e horários sem abrir navegador.")
    parser.add_argument("--max", type=int, default=1, dest="max_videos", help="Máximo de vídeos por execução (padrão: 1 / cadência 24h).")
    parser.add_argument("--headless", action="store_true", help="Executa navegador oculto (padrão: janela visível).")
    parser.add_argument("--fetch-media", action="store_true", help="Baixa tiktok_prontos/ da branch origin/media antes.")
    parser.add_argument("--collect-views", action="store_true", help="Coleta visualizações do TikTok Studio em data/tiktok_views.json.")
    parser.add_argument("--agora", action="store_true", help="Publica imediatamente (Quando publicar = Agora) em vez de agendar.")
    parser.add_argument("--push", action="store_true", help="Faz commit e push de data/tiktok_studio_log.json e tiktok_views.json para main.")
    args = parser.parse_args(argv)

    if args.login:
        proc = open_chrome_for_manual_login()
        proc.wait()
        return 0

    if args.fetch_media:
        fetch_media_from_branch()

    eligible = list_eligible_videos()[: max(0, args.max_videos)]
    slots = [datetime.now(BRT) for _ in eligible] if args.agora else next_free_slots(len(eligible))
    plan = [
        {
            "slug": item["slug"],
            "video_path": item["video_path"],
            "size_kb": round(item["size_bytes"] / 1024, 1),
            "age_hours": item["age_hours"],
            "agendado_para": slot.isoformat(),
        }
        for item, slot in zip(eligible, slots)
    ]

    if args.dry_run:
        _safe_print_json({"dry_run": True, "eligible_count": len(plan), "plan": plan})
        return 0

    if not eligible and not args.collect_views:
        _safe_print_json({"status": "no_eligible_videos", "scheduled": []})
        return 0

    results: list[dict[str, Any]] = []
    views_res: dict[str, Any] | None = None
    with open_tiktok_context(headless=args.headless) as (_, page):
        for item, slot in zip(eligible, slots):
            res = schedule_single_video(page, item, slot, publish_now=args.agora)
            results.append(res)
            if res.get("status") == "blocked":
                print(f"[auto_tiktok] Interrompido: {res['reason']}")
                break
        if args.collect_views:
            views_res = collect_tiktok_views(page)

    # Mostra o resultado antes do git: uma falha no envio do log não pode esconder o que aconteceu
    _safe_print_json({"results": results, "tiktok_views": views_res})
    if args.push and (any(r.get("status") in {"scheduled", "published"} for r in results) or views_res is not None):
        try:
            push_log_to_main()
        except subprocess.CalledProcessError as exc:
            print(f"[auto_tiktok] AVISO: não consegui enviar o log ao GitHub ({exc}). A próxima rodada tenta de novo.")

    has_failure = any(r.get("status") in {"error", "blocked"} for r in results)
    return 1 if has_failure else 0


if __name__ == "__main__":
    sys.exit(main())
