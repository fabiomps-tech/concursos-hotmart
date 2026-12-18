"""Relatório diário determinístico (sem IA) via GitHub Issue + `data/metrics_history.json`.

Verifica:
- Sucesso/falha dos workflows nas últimas 24h (com links)
- Shorts publicados × meta + verificação YouTube oEmbed (`200 = público`)
- Comparativo do teste A/B de voz (Antonio vs. Francisca)
- Cliques na vitrine (Cloudflare Worker KV) e top concursos/áreas
- Alarme de fila parada (se `added_at` mais recente > `STALE_QUEUE_MAX_DAYS`)
- Status de redes pausadas e idade da última atualização da vitrine
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from config import (
    BRT,
    FILA_PATH,
    METRICS_HISTORY_PATH,
    METRICS_SUMMARY_PATH,
    YOUTUBE_PAUSED_PATH,
    YOUTUBE_VIEWS_PATH,
    get_github_repository,
    get_github_token,
    get_stale_queue_max_days,
)
from database import Database
from metrics_dashboard import build_metrics_summary
from scraper import load_queue


def check_stale_queue(
    fila_path: Path | str = FILA_PATH,
    *,
    max_days: int | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verifica se o curso mais recente da fila ultrapassou o limite de dias sem novidade."""
    limit_days = get_stale_queue_max_days() if max_days is None else max_days
    now = now_utc or datetime.now(timezone.utc)
    courses = load_queue(fila_path)
    if not courses:
        return {"stale": True, "reason": "Fila vazia", "age_days": None, "latest_added_at": ""}

    parsed_dates: list[datetime] = []
    for c in courses:
        ts = c.get("added_at", "")
        if not ts:
            continue
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            parsed_dates.append(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
        except ValueError:
            continue

    if not parsed_dates:
        return {"stale": True, "reason": "Sem datas added_at válidas", "age_days": None, "latest_added_at": ""}

    latest = max(parsed_dates)
    age_days = round((now - latest).total_seconds() / 86400.0, 2)
    return {
        "stale": age_days > limit_days,
        "age_days": age_days,
        "max_days": limit_days,
        "latest_added_at": latest.isoformat(),
    }


def fetch_recent_workflow_runs(
    repo: str | None = None,
    token: str | None = None,
    hours: int = 24,
) -> list[dict[str, Any]]:
    gh_repo = (repo if repo is not None else get_github_repository()).strip()
    gh_tok = (token if token is not None else get_github_token()).strip()
    if not (gh_repo and gh_tok):
        return []

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    resp = requests.get(
        f"https://api.github.com/repos/{gh_repo}/actions/runs",
        headers={"Authorization": f"Bearer {gh_tok}", "Accept": "application/vnd.github+json"},
        params={"per_page": 30},
        timeout=20,
    )
    if resp.status_code != 200:
        return []

    runs: list[dict[str, Any]] = []
    for r in resp.json().get("workflow_runs", []):
        created = r.get("created_at", "")
        try:
            dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt >= cutoff:
            runs.append(
                {
                    "name": r.get("name", ""),
                    "status": r.get("status", ""),
                    "conclusion": r.get("conclusion", ""),
                    "url": r.get("html_url", ""),
                }
            )
    return runs


def generate_daily_report(
    db: Database | None = None,
    *,
    fila_path: Path | str = FILA_PATH,
    views_path: Path | str = YOUTUBE_VIEWS_PATH,
    paused_path: Path | str = YOUTUBE_PAUSED_PATH,
    summary_path: Path | str = METRICS_SUMMARY_PATH,
    history_path: Path | str = METRICS_HISTORY_PATH,
    workflow_runs: list[dict[str, Any]] | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Monta título, corpo Markdown e lista de alertas do relatório diário."""
    now = now_utc or datetime.now(timezone.utc)
    database = db or Database()
    summary = build_metrics_summary(database, views_path=views_path, out_path=summary_path)

    alerts: list[str] = []

    # 1. Alarme de fila parada
    queue_status = check_stale_queue(fila_path, now_utc=now)
    if queue_status["stale"]:
        alerts.append(
            f"Fila parada: último curso adicionado há {queue_status['age_days']} dia(s) "
            f"(limite: {queue_status.get('max_days')}d)."
        )

    # 2. Redes pausadas
    yt_paused = Path(paused_path).exists()
    if yt_paused:
        alerts.append("YouTube pausado (`data/youtube_paused.json` ativo — conferir YT_CHANNEL_ID).")

    # 3. Workflows nas últimas 24h
    runs = workflow_runs if workflow_runs is not None else fetch_recent_workflow_runs()
    failed_runs = [r for r in runs if r.get("conclusion") not in {None, "", "success", "skipped"}]
    if failed_runs:
        alerts.append(f"{len(failed_runs)} execução(ões) de workflow falharam nas últimas 24h.")

    # 4. Vídeos vencidos que não estão públicos (oEmbed != 200)
    views_data = {}
    if Path(views_path).exists():
        try:
            views_data = json.loads(Path(views_path).read_text(encoding="utf-8"))
        except Exception:
            views_data = {}
    due_not_public = [
        v for v in views_data.get("videos", []) if v.get("is_due") and not v.get("is_public")
    ]
    if due_not_public:
        alerts.append(f"{len(due_not_public)} Short(s) já vencido(s) não retornaram público no oEmbed.")

    # 5. Idade da última atualização da vitrine
    last_build = summary.get("last_site_build", "")
    site_age_str = "desconhecida"
    if last_build:
        try:
            dt_b = datetime.fromisoformat(last_build.replace("Z", "+00:00"))
            if dt_b.tzinfo is None:
                dt_b = dt_b.replace(tzinfo=timezone.utc)
            hrs = round((now - dt_b).total_seconds() / 3600.0, 1)
            site_age_str = f"{hrs}h atrás"
            if hrs > 24:
                alerts.append(f"Vitrine sem rebuild há {hrs}h.")
        except ValueError:
            pass

    today_brt = now.astimezone(BRT).strftime("%Y-%m-%d")
    if alerts:
        title = f"[{today_brt}] ⚠️ {len(alerts)} ponto(s) de atenção — Relatório Diário"
    else:
        title = f"[{today_brt}] ✅ tudo certo — Relatório Diário"

    ab = summary["voice_ab"]
    clicks = summary["vitrine_clicks"]
    sales = summary["hotmart_sales"]
    tt_views = summary["tiktok_views"]

    lines = [
        f"# Relatório Diário — {today_brt}",
        "",
        "## Pontos de Atenção",
    ]
    if alerts:
        lines.extend(f"- ⚠️ {a}" for a in alerts)
    else:
        lines.append("- ✅ Nenhum ponto de atenção nas últimas 24h.")

    lines.extend(
        [
            "",
            "## Visualizações (YouTube + TikTok — sem IA)",
            f"- YouTube Shorts publicados hoje: **{summary['youtube_today']} / {summary['youtube_daily_target']}**",
            f"- YouTube visualizações totais (rastreadas): **{summary['youtube_total_views']}**",
            f"- Vídeos vencidos não públicos (oEmbed): **{len(due_not_public)}**",
            f"- Status YouTube: **{'PAUSADO' if yt_paused else 'Ativo'}**",
            f"- TikTok visualizações totais: **{tt_views['total_views']}** ({tt_views['videos_count']} vídeo(s) lido(s))",
            "",
            "## Teste A/B de Voz (`edge-tts`)",
            f"- Voz A (Antonio): **{ab['A_antonio']['avg_views']}** views médias ({ab['A_antonio']['count']} vídeos)",
            f"- Voz B (Francisca): **{ab['B_francisca']['avg_views']}** views médias ({ab['B_francisca']['count']} vídeos)",
            "",
            "## Vitrine & Cliques (Cloudflare Worker KV)",
            f"- Cursos publicados: **{summary['courses_in_vitrine']}**",
            f"- Última atualização da vitrine: **{site_age_str}**",
            f"- Total de cliques registrados: **{clicks['total']}**",
            f"- Top concursos: {clicks['top_concursos']}",
            f"- Top áreas: {clicks['top_areas']}",
            "",
            "## Compras & Conversão Hotmart (Webhook sem IA)",
            f"- Compras aprovadas: **{sales['approved_count']}** (reembolsos/cancelamentos: {sales['refunded_count']})",
            f"- Receita rastreada: **R$ {sales['total_revenue']:.2f}** | Comissão: **R$ {sales['total_commission']:.2f}**",
            f"- Taxa de conversão (cliques → compras): **{sales['conversion_rate_pct']}%**",
            f"- Por rede (`src`): {sales['by_src']}",
            f"- Por curso (`sck`): {sales['by_sck']}",
            "",
            "## Fila de Cursos",
            f"- Último `added_at`: `{queue_status['latest_added_at'] or 'n/a'}` ({queue_status['age_days']} dia(s))",
            "",
            "## Workflows (últimas 24h)",
        ]
    )
    if runs:
        for r in runs[:15]:
            icon = "✅" if r["conclusion"] == "success" else ("⏳" if not r["conclusion"] else "❌")
            lines.append(f"- {icon} [{r['name']}]({r['url']}) — `{r['conclusion'] or r['status']}`")
    else:
        lines.append("- Sem dados de workflows disponíveis (configure `GITHUB_TOKEN` / `GITHUB_REPOSITORY`).")

    body = "\n".join(lines) + "\n"

    # Salva snapshot no histórico diário
    hist_path = Path(history_path)
    hist_path.parent.mkdir(parents=True, exist_ok=True)
    history: list[dict[str, Any]] = []
    if hist_path.exists():
        try:
            history = json.loads(hist_path.read_text(encoding="utf-8"))
        except Exception:
            history = []
    history.append(
        {
            "date": today_brt,
            "alerts_count": len(alerts),
            "youtube_today": summary["youtube_today"],
            "youtube_total_views": summary["youtube_total_views"],
            "tiktok_total_views": tt_views["total_views"],
            "total_clicks": clicks["total"],
            "sales_approved": sales["approved_count"],
            "total_commission": sales["total_commission"],
            "voice_ab": ab,
        }
    )
    hist_path.write_text(json.dumps(history[-90:], ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "title": title,
        "body": body,
        "alerts": alerts,
        "stale_queue": queue_status,
    }


def publish_github_issue(title: str, body: str) -> dict[str, Any]:
    """Fecha issues anteriores com label `daily-report` e abre a nova issue diária."""
    repo = get_github_repository()
    token = get_github_token()
    if not (repo and token):
        return {"status": "skipped", "reason": "GITHUB_TOKEN/GITHUB_REPOSITORY ausentes"}

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }
    base = f"https://api.github.com/repos/{repo}/issues"

    # Fecha issues anteriores abertas com a label daily-report
    open_resp = requests.get(
        base,
        headers=headers,
        params={"state": "open", "labels": "daily-report", "per_page": 20},
        timeout=20,
    )
    if open_resp.status_code == 200:
        for iss in open_resp.json():
            requests.patch(
                f"{base}/{iss['number']}",
                headers=headers,
                json={"state": "closed"},
                timeout=15,
            )

    create_resp = requests.post(
        base,
        headers=headers,
        json={"title": title, "body": body, "labels": ["daily-report"]},
        timeout=20,
    )
    create_resp.raise_for_status()
    data = create_resp.json()
    return {"status": "created", "number": data.get("number"), "url": data.get("html_url", "")}


if __name__ == "__main__":
    report = generate_daily_report()
    issue_res = publish_github_issue(report["title"], report["body"])
    print(json.dumps({"title": report["title"], "alerts": report["alerts"], "issue": issue_res}, ensure_ascii=False, indent=2))
