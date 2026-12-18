/**
 * Cloudflare Worker — Contador de Cliques da Vitrine (CLICKS_KV)
 *
 * Endpoints:
 * - POST /track (aceita navigator.sendBeacon com JSON ou text/plain)
 *   Incrementa cliques totais e por dia (BRT) por slug, concurso, area e price.
 * - GET /stats (protegido por Authorization: Bearer <CLICK_TRACKER_TOKEN>)
 *   Devolve agregados ordenados para o relatório diário.
 */

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization",
};

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...CORS_HEADERS,
    },
  });
}

function todayBRT() {
  const now = new Date();
  const brt = new Date(now.getTime() - 3 * 60 * 60 * 1000);
  return brt.toISOString().slice(0, 10);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    if (request.method === "POST" && url.pathname === "/track") {
      let body;
      try {
        const text = await request.text();
        body = JSON.parse(text || "{}");
      } catch {
        return jsonResponse({ error: "invalid_json" }, 400);
      }

      const slug = String(body.slug || "").trim().slice(0, 120);
      if (!slug) {
        return jsonResponse({ error: "missing_slug" }, 400);
      }
      const concurso = String(body.concurso || "desconhecido").trim().slice(0, 80);
      const area = String(body.area || "Geral").trim().slice(0, 60);
      const price = body.price !== undefined && body.price !== null ? Number(body.price) : null;
      const day = todayBRT();

      const key = `slug:${slug}`;
      const existingRaw = await env.CLICKS_KV.get(key);
      const record = existingRaw
        ? JSON.parse(existingRaw)
        : { slug, concurso, area, price, total: 0, by_day: {} };

      record.concurso = concurso;
      record.area = area;
      if (price !== null && !Number.isNaN(price)) {
        record.price = price;
      }
      record.total = (record.total || 0) + 1;
      record.by_day = record.by_day || {};
      record.by_day[day] = (record.by_day[day] || 0) + 1;
      record.last_click_at = new Date().toISOString();

      await env.CLICKS_KV.put(key, JSON.stringify(record));
      return jsonResponse({ ok: true, slug, total: record.total, day });
    }

    if (request.method === "GET" && url.pathname === "/stats") {
      const expected = (env.CLICK_TRACKER_TOKEN || "").trim();
      const auth = (request.headers.get("Authorization") || "").trim();
      if (!expected || auth !== `Bearer ${expected}`) {
        return jsonResponse({ error: "unauthorized" }, 401);
      }

      const list = await env.CLICKS_KV.list({ prefix: "slug:" });
      const items = [];
      for (const k of list.keys) {
        const raw = await env.CLICKS_KV.get(k.name);
        if (raw) {
          try {
            items.push(JSON.parse(raw));
          } catch {
            // ignora registro corrompido
          }
        }
      }

      items.sort((a, b) => (b.total || 0) - (a.total || 0));

      const byConcurso = {};
      const byArea = {};
      const byDay = {};
      const bySlug = {};
      let totalClicks = 0;

      for (const item of items) {
        const count = Number(item.total || 0);
        totalClicks += count;
        bySlug[item.slug] = item;
        byConcurso[item.concurso] = (byConcurso[item.concurso] || 0) + count;
        byArea[item.area] = (byArea[item.area] || 0) + count;
        for (const [day, dCount] of Object.entries(item.by_day || {})) {
          byDay[day] = (byDay[day] || 0) + Number(dCount || 0);
        }
      }

      const sortObj = (obj) =>
        Object.entries(obj)
          .sort((a, b) => b[1] - a[1])
          .map(([name, clicks]) => ({ name, clicks }));

      return jsonResponse({
        total_clicks: totalClicks,
        by_slug: bySlug,
        top_courses: items.slice(0, 20),
        top_concursos: sortObj(byConcurso),
        top_areas: sortObj(byArea),
        by_day: byDay,
        generated_at: new Date().toISOString(),
      });
    }

    return jsonResponse({ error: "not_found" }, 404);
  },
};
