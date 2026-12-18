# Vitrine Concursos (Hotmart) — Ecossistema 100% Autônomo na Nuvem

Operação 100% gratuita na nuvem (**GitHub Actions** + **Cloudflare Pages** + **Cloudflare Workers KV**) para divulgação e venda de cursos preparatórios para concursos públicos na **Hotmart** como afiliado e/ou produtor.

## Arquitetura

- **Fila append-only (`data/cursos_fila.json`)**: sempre adicione novos cursos apenas no **final** da lista para manter `curso_num = posição + 1` fixo.
- **Rastreamento Hotmart (`affiliate.py`)**: injeta `src=<canal>` e `sck=curso_<n>` em URLs `go.hotmart.com`, `pay.hotmart.com` e `hotmart.com` preservando query params existentes.
- **SQLite versionado (`database.py` → `data/cursos.db`)**: `posted_courses`, `published_videos`, `price_history`, `user_searches`, `bot_state`.
- **Vitrine Estática + SEO Programático (`site_builder.py` + `cf_pages_upload.py`)**: busca instantânea (`27`, `nº 27`, `#27`, concurso, banca, área), 9 filtros de área, páginas `/area/<slug>/`, `/curso/<slug>/`, `/privacidade/`, `/termos/`, `sitemap.xml` e `robots.txt`.
- **Click Tracker gratuito (`workers/click-tracker/worker.js`)**: `POST /track` (via `navigator.sendBeacon`) + `GET /stats` protegido por `Bearer <CLICK_TRACKER_TOKEN>`.
- **Roteiro + Voz A/B (`voice_script.py` + `copywriter.py`)**: determinístico, sem IA paga (Gemini `flash-lite` opcional com fallback), Voz A (`pt-BR-AntonioNeural`) vs. Voz B (`pt-BR-FranciscaNeural`).
- **Gerador de Shorts 9:16 (`media_generator.py`)**: 1080×1920, 30 fps, Pillow + OpenCV + `edge-tts` (`WordBoundary`) + FFmpeg (`tpad`/`apad`).
- **Travas operacionais (`agent.py`, `youtube_client.py`, `conferir_precos.py`)**: anti-duplicata (hotlink + 5 primeiras palavras sem acento), cota diária real, trava de canal `YT_CHANNEL_ID` → `data/youtube_paused.json` e auditoria de preço (>5% ou encerrado).
- **Automação (`.github/workflows/`)**: `tick.yml`, `update_deals.yml`, `render_media.yml`, `daily_report.yml`, `publish_long.yml`.

---

## Como Rodar Localmente

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pytest -v
```

Gerar a vitrine localmente em `dist/`:

```bash
python main.py --build-site
```

Renderizar 1 Short de teste localmente (sem subir para redes):

```bash
python main.py --publish-shorts 1 --skip-youtube
```

Auditar preços dos Shorts agendados nas próximas 4 horas:

```bash
python conferir_precos.py listar --horas 4
python conferir_precos.py conferir curso_1 --preco-atual 350.0
python conferir_precos.py confirmar curso_1
```

---

## Setup na Nuvem (100% Gratuito)

1. **Repositório GitHub público**: suba o projeto na branch `main` e configure os **GitHub Secrets** listados em `.env.example`.
2. **Cloudflare Pages**: crie o projeto (ex.: `vitrine-concursos`) e adicione `CF_ACCOUNT_ID`, `CF_API_TOKEN` e `CF_PAGES_PROJECT` nos secrets.
3. **Cloudflare Worker (`workers/click-tracker/`)**:
   - Crie um namespace KV `CLICKS_KV` e coloque o ID em `wrangler.toml`.
   - Rode `wrangler secret put CLICK_TRACKER_TOKEN` e `wrangler deploy`.
   - Salve `CLICK_TRACKER_URL` e `CLICK_TRACKER_TOKEN` nos GitHub Secrets.
4. **YouTube Data API v3**: crie um app OAuth no Google Cloud em modo **Produção** (para o refresh token não expirar em 7 dias) e configure `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` e `YT_CHANNEL_ID`.
5. **Despertador `cron-job.org`**:
   - Crie um token fine-grained no GitHub (apenas 1 repositório, permissão `Actions: Read and write`).
   - Agende um `POST` de hora em hora para:
     `https://api.github.com/repos/<USUARIO>/<REPO>/actions/workflows/tick.yml/dispatches`
   - Body JSON: `{"ref": "main"}` · Resposta esperada: `HTTP 204`.

---

## Checklist de Entrega

- [x] Repositório configurado com `.env.example` e zero segredos no código
- [x] Suíte `pytest` 100% verde
- [ ] Vitrine no Cloudflare Pages com busca por `nº N`, filtro por área, aviso de afiliado, Privacidade e Termos *(build local validado; aguardando secrets Cloudflare para deploy em produção)*
- [ ] Worker de cliques (`POST /track` e `GET /stats`) validado *(código pronto em `workers/click-tracker/worker.js`; aguardando deploy Wrangler)*
- [ ] Primeiro Short renderizado e publicado no canal certo com trava `YT_CHANNEL_ID` *(renderização 9:16 real validada localmente; aguardando secrets YouTube)*
- [x] Registro de publicados impedindo duplicatas no segundo disparo *(validado em `pytest`)*
- [ ] Despertador `cron-job.org` → `tick.yml` testado (HTTP 204) *(workflow pronto; aguardando configuração do cron)*
- [ ] Primeiro relatório diário aberto como Issue no GitHub *(geração + alarme de fila parada validados em `pytest`; aguardando execução no repositório remoto)*
