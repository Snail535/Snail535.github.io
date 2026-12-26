// 下载入口配额 + 热度统计：纯逻辑，不 import 任何 Cloudflare 专有 API，
// 因此可以直接用 Node 跑单测（见 test_handler.mjs）。
//
// 多平台链接：KV 记录兼容旧结构 {url,pwd}，也支持 {quark:{url,pwd},xunlei:{url,pwd},baidu:{url,pwd}}。
// /link 用 platform 参数选择平台；未指定时优先 quark，再退回旧 url。配额按「一次 /link」计，
// 三个平台共用当天额度，不按平台分别扣次数。
//
// 设计要点
// - 计数按「上海时间的自然日」重置，键为 c:<YYYYMMDD>:<ip>。
// - 只有真的发出链接才 +1；键不存在、方法不对都不计数。
// - 链接数据放 KV（i:<key>），代码里不出现任何网盘地址。
// - 热度统计放 D1（hits 表按 天 + 刊物期次 累加），一次下载只写 1 行，不占 KV 的 1000 写/天。
//   /hot 是公开只读接口，给站点上的「本周热榜」用；任何异常都降级为空榜单，绝不影响发链接。

const DAY_TTL = 172800; // 计数键存活 2 天，过期自动回收
const HOT_DAYS = 7; // 热榜默认窗口
const HOT_LIMIT = 20;
const HOT_CACHE_TTL = 600; // 边缘缓存 10 分钟，避免每次访问都打 D1
const HOT_SNAPSHOT = 100; // 缓存里固定存的条数（各页面从同一份快照上切）
const PASS_DAYS = 90; // 通行证默认有效天数
const REDEEM_TRIES = 5; // 每个 IP 每天最多尝试兑换次数（防爆破）
const PASS_DAILY_LIMIT = 100; // 通行证每日下载上限（防爬兜底，正常用户碰不到）
const PASS_MIN_INTERVAL = 5000; // 通行证两次下载最小间隔（毫秒，挡脚本批量抓取）
// 邀请码字符集：去掉 0/O/1/I，避免看错、抄错
const CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

export function shanghaiDay(now) {
  const t = new Date(now + 8 * 3600 * 1000);
  return (
    t.getUTCFullYear() +
    String(t.getUTCMonth() + 1).padStart(2, "0") +
    String(t.getUTCDate()).padStart(2, "0")
  );
}

// 下一个「上海时间 0 点」的毫秒时间戳
export function resetAt(now) {
  const t = new Date(now + 8 * 3600 * 1000);
  return Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate() + 1) - 8 * 3600 * 1000;
}

// 「近 N 天」（含今天）的起始日，返回 YYYYMMDD，可直接和 day 字段做字符串比较
export function windowStart(days, now) {
  const span = Math.max(1, Math.min(365, Number(days) || HOT_DAYS)) - 1;
  return shanghaiDay(now - span * 86400000);
}

function allowedOrigins(env) {
  const raw = env.ALLOWED_ORIGINS || "https://snail535.github.io,https://www.snail535.github.io";
  return raw.split(",").map((s) => s.trim()).filter(Boolean);
}

function corsHeaders(origin, env) {
  const h = { Vary: "Origin" };
  if (origin && allowedOrigins(env).includes(origin)) {
    h["Access-Control-Allow-Origin"] = origin;
    h["Access-Control-Allow-Methods"] = "GET, OPTIONS";
    h["Access-Control-Allow-Headers"] = "Content-Type";
    h["Access-Control-Max-Age"] = "86400";
  }
  return h;
}

// 热榜是公开只读的聚合数据，任何来源都可读（站点可能走 github.io 也可能走自己的域名）
const PUBLIC_CORS = { "Access-Control-Allow-Origin": "*" };

function json(body, status, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...extra,
    },
  });
}

// 从 KV 记录中挑出目标平台的链接。兼容三种写法：
//   1) 旧记录 {url, pwd}
//   2) 新记录 {quark:{url,pwd}, xunlei:{url,pwd}, baidu:{url,pwd}}
//   3) 新记录 {xl_url, xl_pwd, bd_url, bd_pwd}（便于脚本批量生成）
function pickLink(rec, platform) {
  if (!rec) return null;
  var p = String(platform || "quark").toLowerCase();
  var aliases = {
    quark: ["quark", "quark_url", "q_url"],
    xunlei: ["xunlei", "xl", "xunlei_url", "xl_url"],
    baidu: ["baidu", "bd", "baidu_url", "bd_url"],
  };
  var names = aliases[p] || aliases.quark;

  // 结构化平台对象优先
  for (var i = 0; i < names.length; i += 1) {
    var obj = rec[names[i]];
    if (obj && typeof obj === "object" && obj.url) {
      return { url: obj.url, pwd: obj.pwd || "", platform: p };
    }
  }
  // 扁平字段：xxx_url / xxx_pwd
  for (var j = 0; j < names.length; j += 1) {
    var u = rec[names[j] + "_url"];
    if (u) {
      var pwKey = names[j] + "_pwd";
      // 兼容 xl_url -> xl_pwd、xunlei_url -> xunlei_pwd
      if (names[j].endsWith("_url")) pwKey = names[j].replace(/_url$/, "_pwd");
      return { url: u, pwd: rec[pwKey] || "", platform: p };
    }
  }
  // 旧结构兜底：只在请求夸克或未指定平台时使用
  if (p === "quark" && rec.url) return { url: rec.url, pwd: rec.pwd || "", platform: "quark" };
  return null;
}

function linkPlatforms(rec) {
  if (!rec) return [];
  var out = [];
  ["quark", "xunlei", "baidu"].forEach(function (p) {
    if (pickLink(rec, p)) out.push(p);
  });
  return out;
}

// 各平台今日剩余次数。curPlatform 刚计过数（已用 curNext 次），直接算，不再读库。
async function quotaSnapshot(env, counterKey, day, ip, rec, limit, curPlatform, curNext) {
  const out = {};
  for (const p of linkPlatforms(rec)) {
    if (p === curPlatform) {
      out[p] = curNext != null ? Math.max(0, limit - curNext) : limit;
      continue;
    }
    const u = await quotaRead(env, counterKey + ":" + p, day, ip, "dl_" + p);
    out[p] = u == null ? limit : Math.max(0, limit - u);
  }
  return out;
}

// 一次性返回所有可用平台的链接，前端首次取链后全部缓存，
// 之后点其他平台不再调接口（三平台共用每日配额也不会被卡住）
function linkMap(rec) {
  var out = {};
  ["quark", "xunlei", "baidu"].forEach(function (p) {
    var l = pickLink(rec, p);
    if (l) out[p] = { url: l.url, pwd: l.pwd };
  });
  return out;
}

function clientIp(request) {
  const ip = request.headers.get("CF-Connecting-IP");
  if (ip) return ip.trim();
  const xff = request.headers.get("X-Forwarded-For");
  if (xff) return xff.split(",")[0].trim();
  return "0.0.0.0";
}

// 站长白名单：密钥（?t= 或 cookie mg_admin）或固定 IP，都不计数、不受次数限制。
export function isExempt(request, env, url) {
  const ips = (env.BYPASS_IPS || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  if (ips.includes(clientIp(request))) return true;

  const admin = (env.ADMIN_KEY || "").trim();
  if (!admin) return false;
  if (url.searchParams.get("t") === admin) return true;
  const cookie = request.headers.get("Cookie") || "";
  return cookie.split(";").some((c) => c.trim() === `mg_admin=${admin}`);
}

/* ---------------- 热度统计 ---------------- */

// 记一次「真的发出了链接」。任何异常都吞掉：统计坏掉不能让下载入口挂掉。
export async function recordHit(env, key, now = Date.now()) {
  if (!env.DB || !key) return false;
  try {
    await env.DB.prepare(
      "INSERT INTO hits (day, k, n) VALUES (?, ?, 1) ON CONFLICT(day, k) DO UPDATE SET n = n + 1"
    )
      .bind(shanghaiDay(now), key)
      .run();
    return true;
  } catch (e) {
    return false;
  }
}

/* ---------------- 每日计数（D1 优先，KV 兜底） ---------------- */

// 读当前计数。D1 可用读 D1（无记录 = 0）；D1 不可用或出错回退 KV 键 <kkey>。
// 返回 null 表示两个后端都读不了，调用方自行决定降级行为。
async function quotaRead(env, kkey, day, ip, kind) {
  if (env.DB) {
    try {
      const row = await env.DB.prepare(
        "SELECT n FROM quotas WHERE day = ? AND ip = ? AND kind = ?"
      )
        .bind(day, ip, kind)
        .first();
      return row ? Number(row.n) || 0 : 0;
    } catch (e) {
      /* D1 出错，继续试 KV */
    }
  }
  try {
    const raw = await env.LINKS.get(kkey);
    return raw == null ? 0 : Number(raw) || 0;
  } catch (e) {
    return null;
  }
}

// 计数 +1。优先 D1 upsert；D1 不可用时回退 KV put（旧行为，本地测试也走这条路）。
// 返回新值；两个后端都失败才返回 null（例如 KV 配额被打爆的那天）。
async function quotaBump(env, kkey, day, ip, kind) {
  if (env.DB) {
    try {
      await env.DB.prepare(
        "INSERT INTO quotas (day, ip, kind, n) VALUES (?, ?, ?, 1) " +
          "ON CONFLICT(day, ip, kind) DO UPDATE SET n = n + 1"
      )
        .bind(day, ip, kind)
        .run();
      const row = await env.DB.prepare(
        "SELECT n FROM quotas WHERE day = ? AND ip = ? AND kind = ?"
      )
        .bind(day, ip, kind)
        .first();
      return Number(row && row.n) || 1;
    } catch (e) {
      /* D1 出错，掉到 KV */
    }
  }
  try {
    const raw = await env.LINKS.get(kkey);
    const n = (Number(raw) || 0) + 1;
    await env.LINKS.put(kkey, String(n), { expirationTtl: DAY_TTL });
    return n;
  } catch (e) {
    return null;
  }
}

/* ---------------- 通行证防滥用（按 pid 计数，复用 quotas 表） ----------------
 * ip 字段复用为 'p:<pid>'；kind 'pdl' = 通行证当日已用次数（day=上海日期），
 * kind 'last_dl' = 上次下载时间戳（day 固定 'ts'，n 存毫秒）。
 * 计数读不到时一律降级放行：统计坏掉不能把正常用户挡在门外。 */

function passCounterKey(pid) {
  return "p:" + String(pid || "").trim().toLowerCase();
}

// 通行证限额参数：可用环境变量覆盖（测试与临时调整用），默认 100 次/天、5 秒间隔
function passLimits(env) {
  const d = Number(env.PASS_DAILY_LIMIT);
  const i = Number(env.PASS_MIN_INTERVAL_MS);
  return {
    daily: Number.isFinite(d) && d > 0 ? Math.floor(d) : PASS_DAILY_LIMIT,
    interval: Number.isFinite(i) && i >= 0 ? i : PASS_MIN_INTERVAL,
  };
}

// 上次下载时间戳；0 = 没有记录（KV 兜底键也返回 0，等于跳过间隔检查）
async function passLastTs(env, pk) {
  const n = await quotaRead(env, `pts:${pk}`, "ts", pk, "last_dl");
  return n > 0 ? n : 0;
}

// 记录本次下载时间戳（upsert 覆盖，不是累加）
async function passMarkTs(env, pk, now) {
  if (env.DB) {
    try {
      await env.DB.prepare(
        "INSERT INTO quotas (day, ip, kind, n) VALUES ('ts', ?, 'last_dl', ?) " +
          "ON CONFLICT(day, ip, kind) DO UPDATE SET n = excluded.n"
      )
        .bind(pk, now)
        .run();
      return true;
    } catch (e) {
      /* 落库失败就只当没记，不影响发链接 */
    }
  }
  return false;
}

async function queryHot(env, days, limit, now = Date.now()) {
  const empty = { items: [], total: 0 };
  if (!env.DB) return empty;
  const from = windowStart(days, now);
  try {
    const [rows, sum] = await env.DB.batch([
      env.DB.prepare(
        "SELECT k, SUM(n) AS n FROM hits WHERE day >= ? GROUP BY k ORDER BY n DESC, k ASC LIMIT ?"
      ).bind(from, limit),
      env.DB.prepare("SELECT COALESCE(SUM(n), 0) AS n FROM hits WHERE day >= ?").bind(from),
    ]);
    const items = ((rows && rows.results) || []).map((r) => ({ k: r.k, n: Number(r.n) || 0 }));
    const total = Number(((sum && sum.results) || [{}])[0].n) || 0;
    return { items, total };
  } catch (e) {
    return empty;
  }
}

async function hotResponse(request, env, url, ctx, now) {
  const days = Math.max(1, Math.min(90, Number(url.searchParams.get("days")) || HOT_DAYS));
  const limit = Math.max(1, Math.min(100, Number(url.searchParams.get("n")) || HOT_LIMIT));
  // 缓存键只按 days：首页 n=8、榜单页 n=20 共用同一份快照，保证所有页面同一时刻数据一致
  const cacheKey = new URL(url.origin);
  cacheKey.pathname = "/__hot";
  cacheKey.search = `?days=${days}`;

  const cache = typeof caches !== "undefined" && caches.default ? caches.default : null;
  let snapshot = null;
  if (cache) {
    try {
      const hit = await cache.match(cacheKey.toString());
      if (hit) snapshot = await hit.json();
    } catch (e) {
      /* 缓存读失败就当没命中 */
    }
  }
  if (!snapshot || !Array.isArray(snapshot.items)) {
    const { items, total } = await queryHot(env, days, HOT_SNAPSHOT, now);
    snapshot = { ok: true, days, total, updated: new Date(now).toISOString(), items };
    const cached = json(snapshot, 200, {
      ...PUBLIC_CORS,
      "Cache-Control": `public, max-age=${HOT_CACHE_TTL}`,
    });
    if (cache && ctx && typeof ctx.waitUntil === "function") {
      ctx.waitUntil(cache.put(cacheKey.toString(), cached).catch(() => {}));
    }
  }
  // 每个请求从快照上切自己要的条数，重新包一层响应
  return json(
    { ...snapshot, limit, items: snapshot.items.slice(0, limit) },
    200,
    { ...PUBLIC_CORS, "Cache-Control": `public, max-age=${HOT_CACHE_TTL}` }
  );
}

// 站长用的明细：更长窗口 + 按天趋势，需要 ADMIN_KEY
async function statsResponse(env, url, now) {
  const admin = (env.ADMIN_KEY || "").trim();
  if (!admin || url.searchParams.get("t") !== admin) {
    return json({ ok: false, reason: "forbidden" }, 403);
  }
  if (!env.DB) return json({ ok: true, items: [], total: 0, daily: [], note: "db_missing" }, 200);
  const days = Math.max(1, Math.min(365, Number(url.searchParams.get("days")) || 30));
  const limit = Math.max(1, Math.min(500, Number(url.searchParams.get("n")) || 50));
  const from = windowStart(days, now);
  try {
    const [rows, sum, daily] = await env.DB.batch([
      env.DB.prepare(
        "SELECT k, SUM(n) AS n FROM hits WHERE day >= ? GROUP BY k ORDER BY n DESC, k ASC LIMIT ?"
      ).bind(from, limit),
      env.DB.prepare("SELECT COALESCE(SUM(n), 0) AS n FROM hits WHERE day >= ?").bind(from),
      env.DB.prepare("SELECT day, SUM(n) AS n FROM hits WHERE day >= ? GROUP BY day ORDER BY day").bind(from),
    ]);
    return json(
      {
        ok: true,
        days,
        total: Number(((sum && sum.results) || [{}])[0].n) || 0,
        items: ((rows && rows.results) || []).map((r) => ({ k: r.k, n: Number(r.n) || 0 })),
        daily: ((daily && daily.results) || []).map((r) => ({ d: r.day, n: Number(r.n) || 0 })),
      },
      200,
      PUBLIC_CORS
    );
  } catch (e) {
    return json({ ok: false, reason: "db_error", message: String(e && e.message) }, 500, PUBLIC_CORS);
  }
}

/* ---------------- 通行证（邀请码兑换） ---------------- */

function randomToken(len, alphabet) {
  const chars = [];
  try {
    const buf = new Uint8Array(len);
    crypto.getRandomValues(buf);
    for (let i = 0; i < len; i += 1) chars.push(alphabet[buf[i] % alphabet.length]);
  } catch (e) {
    for (let i = 0; i < len; i += 1) chars.push(alphabet[Math.floor(Math.random() * alphabet.length)]);
  }
  return chars.join("");
}

// 校验通行证：D1 里查得到且未过期才算数。返回 { exp } 或 null。
export async function checkPass(env, pid, now = Date.now()) {
  const p = (pid || "").trim();
  if (!env.DB || !p || !/^[a-f0-9]{32}$/i.test(p)) return null;
  try {
    const row = await env.DB.prepare("SELECT exp FROM passes WHERE pid = ?").bind(p.toLowerCase()).first();
    if (row && Number(row.exp) > now) return { exp: Number(row.exp) };
  } catch (e) {
    /* 数据库坏掉就当没有通行证，不能影响发链接 */
  }
  return null;
}

// 兑换邀请码：GET /redeem?code=XXX
// 原子扣减 uses_done，防止一码被并发超用；每个 IP 每天最多试 REDEEM_TRIES 次。
async function redeemResponse(request, env, url, now, ip) {
  const code = (url.searchParams.get("code") || "").trim().toUpperCase();
  if (!code || !/^[A-Z2-9]{8,16}$/.test(code)) {
    return json({ ok: false, reason: "bad_code", message: "邀请码格式不对" }, 400, corsHeaders(request.headers.get("Origin"), env));
  }
  if (!env.DB) return json({ ok: false, reason: "db_missing" }, 503, corsHeaders(request.headers.get("Origin"), env));

  // 尝试次数限制：和下载配额分开计数
  const rday = shanghaiDay(now);
  const tryKey = `r:${rday}:${ip}`;
  const tried = await quotaRead(env, tryKey, rday, ip, "redeem");
  if (tried != null && tried >= REDEEM_TRIES) {
    return json({ ok: false, reason: "try_limit", message: "今天尝试次数太多，明天再来" }, 429, corsHeaders(request.headers.get("Origin"), env));
  }
  await quotaBump(env, tryKey, rday, ip, "redeem");

  const cors = corsHeaders(request.headers.get("Origin"), env);
  try {
    const row = await env.DB.prepare(
      "SELECT uses_max, uses_done, days FROM codes WHERE code = ?"
    ).bind(code).first();
    if (!row) return json({ ok: false, reason: "bad_code", message: "邀请码不存在或已被删掉" }, 404, cors);

    const upd = await env.DB.prepare(
      "UPDATE codes SET uses_done = uses_done + 1 WHERE code = ? AND uses_done < uses_max"
    ).bind(code).run();
    if (!upd || !upd.meta || upd.meta.changes !== 1) {
      return json({ ok: false, reason: "code_used", message: "这个邀请码的可兑换次数已用完" }, 409, cors);
    }

    const days = Number(row.days) || PASS_DAYS;
    const exp = now + days * 86400000;
    const pid = randomToken(32, "0123456789abcdef");
    await env.DB.prepare(
      "INSERT INTO passes (pid, code, exp, created) VALUES (?, ?, ?, ?)"
    ).bind(pid, code, exp, now).run();

    return json({ ok: true, pid, exp, days }, 200, cors);
  } catch (e) {
    return json({ ok: false, reason: "db_error", message: "系统开小差，请稍后再试" }, 500, cors);
  }
}

// 查通行证状态：GET /pass?p=<pid>
async function passStatusResponse(request, env, url, now) {
  const cors = corsHeaders(request.headers.get("Origin"), env);
  const info = await checkPass(env, url.searchParams.get("p"), now);
  return json(info ? { ok: true, valid: true, exp: info.exp } : { ok: true, valid: false }, 200, cors);
}

// 站长发邀请码：GET /gen?t=<ADMIN_KEY>&n=5&uses=1&days=90&note=
async function genResponse(env, url, now) {
  const admin = (env.ADMIN_KEY || "").trim();
  if (!admin || url.searchParams.get("t") !== admin) {
    return json({ ok: false, reason: "forbidden" }, 403, PUBLIC_CORS);
  }
  if (!env.DB) return json({ ok: false, reason: "db_missing" }, 503, PUBLIC_CORS);
  const n = Math.max(1, Math.min(50, Number(url.searchParams.get("n")) || 5));
  const uses = Math.max(1, Math.min(100, Number(url.searchParams.get("uses")) || 1));
  const days = Math.max(1, Math.min(365, Number(url.searchParams.get("days")) || PASS_DAYS));
  const note = (url.searchParams.get("note") || "").slice(0, 60);
  const codes = [];
  try {
    for (let i = 0; i < n; i += 1) {
      const code = randomToken(12, CODE_ALPHABET);
      await env.DB.prepare(
        "INSERT INTO codes (code, uses_max, uses_done, days, created_at, note) VALUES (?, ?, 0, ?, ?, ?)"
      ).bind(code, uses, days, now, note).run();
      codes.push(code);
    }
  } catch (e) {
    return json({ ok: false, reason: "db_error", message: String(e && e.message) }, 500, PUBLIC_CORS);
  }
  return json({ ok: true, uses, days, note, codes }, 200, PUBLIC_CORS);
}

// 站长看码况：GET /codes?t=<ADMIN_KEY>
async function codesResponse(env, url) {
  const admin = (env.ADMIN_KEY || "").trim();
  if (!admin || url.searchParams.get("t") !== admin) {
    return json({ ok: false, reason: "forbidden" }, 403, PUBLIC_CORS);
  }
  if (!env.DB) return json({ ok: true, codes: [], passes: 0, note: "db_missing" }, 200, PUBLIC_CORS);
  try {
    const [codes, passes] = await env.DB.batch([
      env.DB.prepare(
        "SELECT code, uses_max, uses_done, days, created_at, note FROM codes ORDER BY created_at DESC LIMIT 200"
      ),
      env.DB.prepare("SELECT COUNT(*) AS n FROM passes"),
    ]);
    return json(
      {
        ok: true,
        codes: ((codes && codes.results) || []).map((r) => ({
          code: r.code,
          uses: `${r.uses_done}/${r.uses_max}`,
          days: r.days,
          note: r.note || "",
          created_at: Number(r.created_at),
          dead: r.uses_done >= r.uses_max,
        })),
        passes: Number(((passes && passes.results) || [{}])[0].n) || 0,
      },
      200,
      PUBLIC_CORS
    );
  } catch (e) {
    return json({ ok: false, reason: "db_error", message: String(e && e.message) }, 500, PUBLIC_CORS);
  }
}



// 站长吊销通行证：GET /revoke?t=<ADMIN_KEY>&pid=<32hex>（或 &code=<邀请码> 撤掉该码发出的全部通行证）
// 删行即时生效：checkPass 查不到记录，通行证立刻失效。
async function revokeResponse(env, url) {
  const admin = (env.ADMIN_KEY || "").trim();
  if (!admin || url.searchParams.get("t") !== admin) {
    return json({ ok: false, reason: "forbidden" }, 403, PUBLIC_CORS);
  }
  if (!env.DB) return json({ ok: false, reason: "db_missing" }, 503, PUBLIC_CORS);
  const pid = (url.searchParams.get("pid") || "").trim().toLowerCase();
  const code = (url.searchParams.get("code") || "").trim().toUpperCase();
  if (!pid && !code) {
    return json({ ok: false, reason: "bad_target", message: "需要 pid 或 code 参数" }, 400, PUBLIC_CORS);
  }
  try {
    const res =
      pid && /^[a-f0-9]{32}$/i.test(pid)
        ? await env.DB.prepare("DELETE FROM passes WHERE pid = ?").bind(pid).run()
        : await env.DB.prepare("DELETE FROM passes WHERE code = ?").bind(code).run();
    return json({ ok: true, removed: (res && res.meta && res.meta.changes) || 0 }, 200, PUBLIC_CORS);
  } catch (e) {
    return json({ ok: false, reason: "db_error", message: String(e && e.message) }, 500, PUBLIC_CORS);
  }
}

/* ---------------- 入口 ---------------- */

export async function handle(request, env, now = Date.now(), ctx = null) {
  const url = new URL(request.url);
  const origin = request.headers.get("Origin");
  const cors = corsHeaders(origin, env);

  if (request.method === "OPTIONS") {
    const allow = url.pathname === "/hot" ? { ...PUBLIC_CORS } : cors;
    return new Response(null, { status: 204, headers: allow });
  }

  // 热榜 / 明细 / 通行证：公开数据与功能，不做来源限制
  if (url.pathname === "/hot") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405, PUBLIC_CORS);
    return hotResponse(request, env, url, ctx, now);
  }
  if (url.pathname === "/redeem") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405);
    return redeemResponse(request, env, url, now, clientIp(request));
  }
  if (url.pathname === "/pass") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405);
    return passStatusResponse(request, env, url, now);
  }
  // 安卓客户端版本自检：KV 键 app:apk = { version, url, notes }；无记录时 ok:false
  if (url.pathname === "/version") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405, PUBLIC_CORS);
    const rec = await env.LINKS.get("app:apk", { type: "json" });
    if (!rec || !rec.version || !rec.url) {
      return json({ ok: false, reason: "no_release" }, 200, PUBLIC_CORS);
    }
    return json(
      { ok: true, version: rec.version, url: rec.url, notes: rec.notes || "" },
      200,
      PUBLIC_CORS
    );
  }
  if (url.pathname === "/gen" || url.pathname === "/codes") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405, PUBLIC_CORS);
    return url.pathname === "/gen" ? genResponse(env, url, now) : codesResponse(env, url);
  }
  if (url.pathname === "/revoke") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405, PUBLIC_CORS);
    return revokeResponse(env, url);
  }
  if (url.pathname === "/stats") {
    if (request.method !== "GET") return json({ ok: false, reason: "method" }, 405);
    return statsResponse(env, url, now);
  }

  // 浏览器里从别的站点发起的调用一律拒掉；不带 Origin 的直接请求（curl、本机调试）才放行
  if (origin && !cors["Access-Control-Allow-Origin"]) {
    return json({ ok: false, reason: "origin" }, 403, { Vary: "Origin" });
  }
  if (request.method !== "GET") {
    return json({ ok: false, reason: "method" }, 405, cors);
  }
  if (url.pathname !== "/link") {
    return json({ ok: true, service: "magazine-links", limit: Number(env.DAILY_LIMIT) || 1 }, 200, cors);
  }

  const key = url.searchParams.get("k");
  if (!key) return json({ ok: false, reason: "missing_key" }, 400, cors);
  const platform = (url.searchParams.get("platform") || "quark").toLowerCase();

  const limit = Number(env.DAILY_LIMIT) || 1;
  const ip = clientIp(request);
  const day = shanghaiDay(now);
  const counterKey = `c:${day}:${ip}`;
  const reset = resetAt(now);

  // 站长自己：不计数、直接发链接，方便随时验证网盘是否有效
  if (isExempt(request, env, url)) {
    const rec = await env.LINKS.get(`i:${key}`, { type: "json" });
    const link = pickLink(rec, platform);
    if (!link) {
      return json({ ok: false, reason: "not_found", platforms: linkPlatforms(rec) }, 404, cors);
    }
    return json(
      {
        ok: true,
        url: link.url,
        pwd: link.pwd,
        platform: link.platform,
        platforms: linkPlatforms(rec),
        links: linkMap(rec),
        used: 0,
        limit,
        remaining: limit,
        bypass: true,
        resetAt: reset,
      },
      200,
      cors
    );
  }

  // 持通行证：正常使用依旧顺手，但对脚本批量抓取设两道闸——
  // 1) 最小间隔（默认 5 秒，人手点不受影响）；2) 每日上限（默认 100 期，正常用户碰不到）。
  // 计数按 pid 走 D1 quotas 表；读不到计数时降级放行，不能误伤正常用户。
  const passInfo = await checkPass(env, url.searchParams.get("p"), now);
  if (passInfo) {
    const rec = await env.LINKS.get(`i:${key}`, { type: "json" });
    const link = pickLink(rec, platform);
    if (!link) {
      return json({ ok: false, reason: "not_found", platforms: linkPlatforms(rec) }, 404, cors);
    }
    const lim = passLimits(env);
    const pk = passCounterKey(url.searchParams.get("p"));
    const lastTs = await passLastTs(env, pk);
    if (lim.interval > 0 && lastTs > 0 && now - lastTs < lim.interval) {
      return json(
        {
          ok: false,
          reason: "rate",
          pass: true,
          retryAfter: lim.interval - (now - lastTs),
          message: "下载太频繁了，休息几秒再试",
          resetAt: reset,
        },
        429,
        cors
      );
    }
    const pday = shanghaiDay(now);
    const pUsed = await quotaRead(env, `pc:${pday}:${pk}`, pday, pk, "pdl");
    if (pUsed != null && pUsed >= lim.daily) {
      return json(
        {
          ok: false,
          reason: "pass_limit",
          pass: true,
          used: pUsed,
          limit: lim.daily,
          message: "通行证今天的下载额度用完了，第二天 0 点恢复",
          resetAt: reset,
        },
        429,
        cors
      );
    }
    await quotaBump(env, `pc:${pday}:${pk}`, pday, pk, "pdl");
    await passMarkTs(env, pk, now);
    await recordHit(env, key, now);
    return json(
      {
        ok: true,
        url: link.url,
        pwd: link.pwd,
        platform: link.platform,
        platforms: linkPlatforms(rec),
        links: linkMap(rec),
        used: 0,
        limit,
        remaining: limit,
        pass: true,
        passUsed: (pUsed != null ? pUsed : 0) + 1,
        passLimit: lim.daily,
        exp: passInfo.exp,
        resetAt: reset,
      },
      200,
      cors
    );
  }

  const rec = await env.LINKS.get(`i:${key}`, { type: "json" });
  const link = pickLink(rec, platform);
  if (!link) {
    return json({ ok: false, reason: "not_found", platforms: linkPlatforms(rec) }, 404, cors);
  }

  // 每个网盘各自一套每日配额：kind 与 KV 兜底键都带平台名，互不影响
  const plat = link.platform;
  const platCounterKey = counterKey + ":" + plat;
  const used = await quotaRead(env, platCounterKey, day, ip, "dl_" + plat);
  if (used != null && used >= limit) {
    const quota = await quotaSnapshot(env, counterKey, day, ip, rec, limit, plat, used);
    return json(
      { ok: false, reason: "limit", used, limit, quota, platforms: linkPlatforms(rec), resetAt: reset },
      429,
      cors
    );
  }

  const bumped = await quotaBump(env, platCounterKey, day, ip, "dl_" + plat);
  const next = bumped != null ? bumped : (used != null ? used + 1 : 1);

  // 热度 +1：写 D1，不占 KV 配额；失败也不影响本次发链接
  await recordHit(env, key, now);

  // 正常路径只发本次请求平台的链接，各平台额度独立消耗；
  // 其他平台的链接要靠访客自己点对应按钮、消耗对应额度来取
  const quota = await quotaSnapshot(env, counterKey, day, ip, rec, limit, plat, next);

  return json(
    {
      ok: true,
      url: link.url,
      pwd: link.pwd,
      platform: link.platform,
      platforms: linkPlatforms(rec),
      quota,
      used: next,
      limit,
      remaining: Math.max(0, limit - next),
      resetAt: reset,
    },
    200,
    cors
  );
}
