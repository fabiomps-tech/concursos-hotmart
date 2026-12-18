/**
 * Cloudflare Worker — Contador de Cliques + Webhook de Compras Hotmart (CLICKS_KV)
 *
 * Endpoints:
 * - POST /track (navigator.sendBeacon com JSON ou text/plain)
 *   Incrementa cliques totais e por dia (BRT) por slug, concurso, area e price.
 * - POST /hotmart-webhook (Webhook oficial Hotmart validado via X-HOTMART-HOTTOK)
 *   Registra compras aprovadas/concluídas/reembolsadas de forma idempotente por
 *   transaction ID com src (rede) e sck (curso_N).
 * - GET /stats (protegido por Authorization: Bearer <CLICK_TRACKER_TOKEN>)
 *   Devolve agregados de cliques + vendas + taxa de conversão para o relatório diário.
 */

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization, X-HOTMART-HOTTOK",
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

function parseHotmartWebhook(body) {
  const event = String(body.event || body.status || "").toUpperCase();
  const data = body.data || {};
  const purchase = data.purchase || {};
  const product = data.product || {};
  const origin = purchase.origin || {};
  const commissions = Array.isArray(data.commissions) ? data.commissions : [];

  const transaction = String(
    purchase.transaction || body.transaction || ""
  ).trim();

  const priceValue = Number(
    (purchase.price && purchase.price.value) ||
      (purchase.full_price && purchase.full_price.value) ||
      body.price ||
      0
  );
  const currency = String(
    (purchase.price && purchase.price.currency_value) || "BRL"
  );

  let commissionValue = 0;
  for (const c of commissions) {
    if (String(c.source || "").toUpperCase() === "AFFILIATE" || commissions.length === 1) {
      commissionValue += Number(c.value || 0);
    }
  }
  if (!commissionValue && body.cms_aff) {
    commissionValue = Number(body.cms_aff) || 0;
  }

  const src = String(origin.src || body.src || "direto").trim().toLowerCase() || "direto";
  const sck = String(origin.sck || body.sck || "desconhecido").trim().toLowerCase() || "desconhecido";
  const productName = String(product.name || body.prod_name || "Curso Hotmart").trim();

  let status = "other";
  if (event === "PURCHASE_APPROVED" || event === "PURCHASE_COMPLETE" || event === "APPROVED" || event === "COMPLETE") {
    status = "approved";
  } else if (
    event === "PURCHASE_REFUNDED" ||
    event === "PURCHASE_CANCELED" ||
    event === "PURCHASE_CHARGEBACK" ||
    event === "REFUNDED" ||
    event === "CANCELED"
  ) {
    status = "refunded";
  }

  return {
    transaction,
    event,
    status,
    product_name: productName,
    price: Number.isNaN(priceValue) ? 0 : Math.round(priceValue * 100) / 100,
    commission: Number.isNaN(commissionValue) ? 0 : Math.round(commissionValue * 100) / 100,
    currency,
    src,
    sck,
    day: todayBRT(),
    updated_at: new Date().toISOString(),
  };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    // 1. Rastreamento de cliques na vitrine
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

    // 2. Webhook oficial de vendas da Hotmart (sem IA, idempotente por transaction)
    if (request.method === "POST" && url.pathname === "/hotmart-webhook") {
      let body;
      try {
        const text = await request.text();
        body = JSON.parse(text || "{}");
      } catch {
        return jsonResponse({ error: "invalid_json" }, 400);
      }

      const expectedHottok = (env.HOTMART_HOTTOK || "").trim();
      const receivedHottok = (
        request.headers.get("X-HOTMART-HOTTOK") ||
        body.hottok ||
        ""
      ).trim();

      if (!expectedHottok || receivedHottok !== expectedHottok) {
        return jsonResponse({ error: "unauthorized_hottok" }, 401);
      }

      const sale = parseHotmartWebhook(body);
      if (!sale.transaction) {
        return jsonResponse({ error: "missing_transaction" }, 400);
      }

      const saleKey = `sale:${sale.transaction}`;
      await env.CLICKS_KV.put(saleKey, JSON.stringify(sale));
      return jsonResponse({
        ok: true,
        transaction: sale.transaction,
        status: sale.status,
        src: sale.src,
        sck: sale.sck,
      });
    }

    // 3. Estatísticas consolidadas (cliques + vendas + conversão)
    if (request.method === "GET" && url.pathname === "/stats") {
      const expected = (env.CLICK_TRACKER_TOKEN || "").trim();
      const auth = (request.headers.get("Authorization") || "").trim();
      if (!expected || auth !== `Bearer ${expected}`) {
        return jsonResponse({ error: "unauthorized" }, 401);
      }

      // Cliques
      const clickList = await env.CLICKS_KV.list({ prefix: "slug:" });
      const items = [];
      for (const k of clickList.keys) {
        const raw = await env.CLICKS_KV.get(k.name);
        if (raw) {
          try {
            items.push(JSON.parse(raw));
          } catch {
            // ignora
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

      // Vendas Hotmart
      const saleList = await env.CLICKS_KV.list({ prefix: "sale:" });
      const salesRecords = [];
      for (const k of saleList.keys) {
        const raw = await env.CLICKS_KV.get(k.name);
        if (raw) {
          try {
            salesRecords.push(JSON.parse(raw));
          } catch {
            // ignora
          }
        }
      }

      let approvedCount = 0;
      let refundedCount = 0;
      let totalRevenue = 0;
      let totalCommission = 0;
      const salesBySrc = {};
      const salesBySck = {};
      const salesByDay = {};

      for (const s of salesRecords) {
        if (s.status === "approved") {
          approvedCount += 1;
          totalRevenue += Number(s.price || 0);
          totalCommission += Number(s.commission || 0);

          const srcKey = s.src || "direto";
          if (!salesBySrc[srcKey]) {
            salesBySrc[srcKey] = { src: srcKey, sales: 0, revenue: 0, commission: 0 };
          }
          salesBySrc[srcKey].sales += 1;
          salesBySrc[srcKey].revenue = Math.round((salesBySrc[srcKey].revenue + Number(s.price || 0)) * 100) / 100;
          salesBySrc[srcKey].commission = Math.round((salesBySrc[srcKey].commission + Number(s.commission || 0)) * 100) / 100;

          const sckKey = s.sck || "desconhecido";
          if (!salesBySck[sckKey]) {
            salesBySck[sckKey] = { sck: sckKey, sales: 0, revenue: 0, commission: 0 };
          }
          salesBySck[sckKey].sales += 1;
          salesBySck[sckKey].revenue = Math.round((salesBySck[sckKey].revenue + Number(s.price || 0)) * 100) / 100;
          salesBySck[sckKey].commission = Math.round((salesBySck[sckKey].commission + Number(s.commission || 0)) * 100) / 100;

          const d = s.day || "unknown";
          salesByDay[d] = (salesByDay[d] || 0) + 1;
        } else if (s.status === "refunded") {
          refundedCount += 1;
        }
      }

      salesRecords.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));

      const sortObj = (obj) =>
        Object.entries(obj)
          .sort((a, b) => b[1] - a[1])
          .map(([name, clicks]) => ({ name, clicks }));

      const conversionRate =
        totalClicks > 0 ? Math.round((approvedCount / totalClicks) * 10000) / 100 : 0;

      return jsonResponse({
        total_clicks: totalClicks,
        by_slug: bySlug,
        top_courses: items.slice(0, 20),
        top_concursos: sortObj(byConcurso),
        top_areas: sortObj(byArea),
        by_day: byDay,
        sales: {
          approved_count: approvedCount,
          refunded_count: refundedCount,
          total_revenue: Math.round(totalRevenue * 100) / 100,
          total_commission: Math.round(totalCommission * 100) / 100,
          conversion_rate_pct: conversionRate,
          by_src: Object.values(salesBySrc).sort((a, b) => b.sales - a.sales),
          by_sck: Object.values(salesBySck).sort((a, b) => b.sales - a.sales),
          by_day: salesByDay,
          recent: salesRecords.slice(0, 10),
        },
        generated_at: new Date().toISOString(),
      });
    }

    return jsonResponse({ error: "not_found" }, 404);
  },
};
