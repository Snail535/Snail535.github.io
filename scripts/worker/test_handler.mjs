// 本地单测：node scripts/worker/test_handler.mjs
// 用内存 KV 模拟 Cloudflare KV，验证配额、跨域、日期重置等行为。
import { handle, shanghaiDay, resetAt } from "./handler.js";

class MemoryKV {
  constructor() {
    this.map = new Map();
    this.writes = 0;
  }
  async get(key, opts) {
    const v = this.map.get(key);
    if (v === undefined) return null;
    if (opts && opts.type === "json") return JSON.parse(v);
    return v;
  }
  async put(key, value, opts) {
    this.map.set(key, value);
    this.writes += 1;
  }
}

const env = { LINKS: new MemoryKV(), DAILY_LIMIT: "5", ALLOWED_ORIGINS: "https://snail535.github.io" };
const ORIGIN = "https://snail535.github.io";
const T0 = Date.UTC(2026, 10, 10, 4, 0, 0); // 2026-11-10 12:00 +08:00

function req(path, { ip = "1.2.3.4", method = "GET", origin = ORIGIN } = {}) {
  const headers = new Headers();
  if (ip) headers.set("CF-Connecting-IP", ip);
  if (origin) headers.set("Origin", origin);
  return new Request(`https://dl.example.com${path}`, { method, headers });
}

let pass = 0;
let fail = 0;
function check(name, cond, detail = "") {
  if (cond) {
    pass += 1;
    console.log(`  ok   ${name}`);
  } else {
    fail += 1;
    console.log(`  FAIL ${name} ${detail}`);
  }
}

// 准备两条链接
await env.LINKS.put("i:magazines/economist/2025-01-04-usa", JSON.stringify({ url: "https://pan.quark.cn/s/aaa", pwd: "" }));
await env.LINKS.put("i:magazines/fhm/2025-02-canada", JSON.stringify({ url: "https://pan.quark.cn/s/bbb", pwd: "k3x9" }));
// 多平台链接：同一期三个平台各一条
await env.LINKS.put(
  "i:magazines/the-week-junior/2026-12-05-uk",
  JSON.stringify({
    url: "https://pan.quark.cn/s/qk1",
    pwd: "qpwd",
    xunlei: { url: "https://pan.xunlei.com/s/xl1", pwd: "xlpwd" },
    baidu_url: "https://pan.baidu.com/s/bd1",
    baidu_pwd: "bdpwd",
  })
);

console.log("日期工具");
check("上海日期", shanghaiDay(T0) === "20261110", shanghaiDay(T0));
check("重置时间 = 次日 0 点", new Date(resetAt(T0)).toISOString() === "2026-11-10T16:00:00.000Z", new Date(resetAt(T0)).toISOString());

console.log("\n多平台链接（每平台独立配额）");
const MP = "/link?k=magazines/the-week-junior/2026-12-05-uk";
const mpQ = await (await handle(req(MP, { ip: "30.0.0.1" }), env, T0)).json();
check("默认取夸克", mpQ.ok === true && mpQ.url === "https://pan.quark.cn/s/qk1" && mpQ.pwd === "qpwd", JSON.stringify(mpQ));
check("响应带平台清单", Array.isArray(mpQ.platforms) && mpQ.platforms.join(",") === "quark,xunlei,baidu", JSON.stringify(mpQ.platforms));
check("普通响应不带全平台链接表", mpQ.links === undefined, JSON.stringify(mpQ.links));
check("响应带各平台余量", mpQ.quota && mpQ.quota.quark === 4 && mpQ.quota.xunlei === 5 && mpQ.quota.baidu === 5, JSON.stringify(mpQ.quota));
const mpX = await (await handle(req(MP + "&platform=xunlei", { ip: "30.0.0.1" }), env, T0)).json();
check("迅雷平台取链", mpX.ok === true && mpX.url === "https://pan.xunlei.com/s/xl1" && mpX.pwd === "xlpwd" && mpX.platform === "xunlei", JSON.stringify(mpX));
check("迅雷取链不消耗夸克配额", mpX.quota && mpX.quota.quark === 4 && mpX.quota.xunlei === 4, JSON.stringify(mpX.quota));
const mpB = await (await handle(req(MP + "&platform=baidu", { ip: "30.0.0.1" }), env, T0)).json();
check("百度平台取链（扁平字段）", mpB.ok === true && mpB.url === "https://pan.baidu.com/s/bd1" && mpB.pwd === "bdpwd" && mpB.platform === "baidu", JSON.stringify(mpB));
// 已用夸克 2 次，再来 4 次后第 5 次用尽
for (let i = 0; i < 4; i += 1) await handle(req(MP, { ip: "30.0.0.1" }), env, T0);
const mpOver = await handle(req(MP, { ip: "30.0.0.1" }), env, T0);
const mpOverBody = await mpOver.json();
check("夸克超限 429", mpOver.status === 429 && mpOverBody.reason === "limit", `status=${mpOver.status}`);
check("429 带各平台余量", mpOverBody.quota && mpOverBody.quota.quark === 0 && mpOverBody.quota.xunlei === 4 && mpOverBody.quota.baidu === 4, JSON.stringify(mpOverBody.quota));
const mpXL2 = await handle(req(MP + "&platform=xunlei", { ip: "30.0.0.1" }), env, T0);
check("夸克用完不影响迅雷独立配额", mpXL2.status === 200, `status=${mpXL2.status}`);
const oldRec = await (await handle(req("/link?k=magazines/fhm/2025-02-canada", { ip: "30.0.0.2" }), env, T0)).json();
check("旧记录仍走夸克兜底", oldRec.ok === true && oldRec.url === "https://pan.quark.cn/s/bbb", JSON.stringify(oldRec));
const oldXL = await handle(req("/link?k=magazines/fhm/2025-02-canada&platform=xunlei", { ip: "30.0.0.2" }), env, T0);
check("旧记录缺平台时 404 并列出可用平台", oldXL.status === 404, `status=${oldXL.status}`);

console.log("\n配额（5 次/天）");
const K = "/link?k=magazines/economist/2025-01-04-usa";
const writesBeforeQuota = env.LINKS.writes;
for (let i = 1; i <= 5; i += 1) {
  const r = await handle(req(K), env, T0);
  const b = await r.json();
  check(`第 ${i} 次放行，剩余 ${5 - i}`, r.status === 200 && b.ok && b.remaining === 5 - i, `status=${r.status} ${JSON.stringify(b)}`);
}

const sixth = await handle(req(K), env, T0);
const sixthBody = await sixth.json();
check("第 6 次被拒 429", sixth.status === 429 && sixthBody.reason === "limit", `status=${sixth.status}`);
check("被拒后不再写 KV", env.LINKS.writes === writesBeforeQuota + 5, `writes=${env.LINKS.writes} before=${writesBeforeQuota}`);

console.log("\n换 IP 不受影响");
const other = await handle(req(K, { ip: "5.6.7.8" }), env, T0);
const otherBody = await other.json();
check("不同 IP 仍有完整 5 次", other.status === 200 && otherBody.remaining === 4, `status=${other.status}`);

console.log("\n跨天重置");
const tomorrow = T0 + 86400000;
const reset = await handle(req(K), env, tomorrow);
const resetBody = await reset.json();
check("次日 0 点后恢复", reset.status === 200 && resetBody.used === 1, `status=${reset.status}`);

console.log("\n不存在 / 参数错误不计数");
const before = env.LINKS.writes;
const missing = await handle(req("/link?k=magazines/nope/nope", { ip: "9.9.9.9" }), env, T0);
check("未知 key 返回 404", missing.status === 404);
check("未知 key 不写计数", env.LINKS.writes === before, `writes=${env.LINKS.writes}`);
const noKey = await handle(req("/link", { ip: "9.9.9.9" }), env, T0);
check("缺 key 返回 400", noKey.status === 400);

console.log("\n跨域");
const pre = await handle(req(K, { method: "OPTIONS" }), env, T0);
check("预检 204 且带允许来源", pre.status === 204 && pre.headers.get("Access-Control-Allow-Origin") === ORIGIN);
const evil = await handle(req(K, { origin: "https://evil.example.com" }), env, T0);
check("陌生站点不给 CORS 头", evil.headers.get("Access-Control-Allow-Origin") === null);
check("陌生站点直接 403", evil.status === 403);
const noOrigin = await handle(req(K, { ip: "4.4.4.4", origin: null }), env, T0);
check("无 Origin 的直接请求放行（curl 调试用）", noOrigin.status === 200, `status=${noOrigin.status}`);

const health = await handle(req("/"), env, T0);
check("根路径自检可用", health.status === 200);

console.log("\n站长白名单");
const KEY = "k3J9xQ2mT7pR5vW8";
const envAdmin = { ...env, ADMIN_KEY: KEY, BYPASS_IPS: "8.8.8.8" }; // 复用同一份 KV
const w0 = env.LINKS.writes;
const withT = await handle(req(K + "&t=" + KEY, { ip: "5.5.5.5" }), envAdmin, T0);
check("带密钥取链成功", withT.status === 200 && (await withT.json()).bypass === true);
check("密钥调用不写计数", env.LINKS.writes === w0, `writes=${env.LINKS.writes}`);

const withCookie = await handle(
  new Request(`https://dl.example.com${K}`, {
    headers: { "CF-Connecting-IP": "5.5.5.5", Origin: ORIGIN, Cookie: `mg_admin=${KEY}` },
  }),
  envAdmin,
  T0
);
check("cookie 方式同样豁免", withCookie.status === 200);

const wrongT = await handle(req(K + "&t=nope", { ip: "6.6.6.6" }), envAdmin, T0);
check("错误密钥按普通访客计数", wrongT.status === 200 && env.LINKS.writes === w0 + 1, `writes=${env.LINKS.writes}`);

const byIp = await handle(req(K, { ip: "8.8.8.8" }), envAdmin, T0);
check("白名单 IP 豁免", byIp.status === 200 && (await byIp.json()).bypass === true);

const noSecret = await handle(req(K + "&t=", { ip: "7.7.7.7" }), env, T0);
check("未配置密钥时不影响普通计数", noSecret.status === 200);

/* ---------------- 热度统计（D1 内存模拟） ---------------- */
class StubDB {
  constructor() {
    this.rows = new Map(); // "day|k" -> n
    this.quota = new Map(); // "day|ip|kind" -> n
    this.boom = false;
    this.writes = 0;
  }
  prepare(sql) {
    const self = this;
    const stmt = (args) => ({
      all: async () => self._all(sql, args),
      run: async () => self._run(sql, args),
      first: async () => (await self._all(sql, args))[0] || null,
    });
    return {
      bind: (...args) => stmt(args),
      ...stmt([]),
    };
  }
  async batch(list) {
    const out = [];
    for (const s of list) out.push(await s.all());
    return out;
  }
  async _run(sql, args) {
    if (this.boom) throw new Error("d1 down");
    if (sql.includes("INSERT INTO hits")) {
      const id = `${args[0]}|${args[1]}`;
      this.rows.set(id, (this.rows.get(id) || 0) + 1);
      this.writes += 1;
      return { success: true };
    }
    if (sql.includes("INSERT INTO quotas")) {
      const id = `${args[0]}|${args[1]}|${args[2]}`;
      this.quota.set(id, (this.quota.get(id) || 0) + 1);
      return { success: true };
    }
    throw new Error("unsupported sql " + sql);
  }
  async _all(sql, args) {
    if (this.boom) throw new Error("d1 down");
    if (sql.includes("SELECT n FROM quotas")) {
      const n = this.quota.get(`${args[0]}|${args[1]}|${args[2]}`) || 0;
      return [{ n }];
    }
    const all = [...this.rows.entries()].map(([id, n]) => {
      const [day, k] = id.split("|");
      return { day, k, n };
    });
    const from = args[0];
    if (sql.includes("GROUP BY k")) {
      const agg = new Map();
      all.filter((r) => r.day >= from).forEach((r) => agg.set(r.k, (agg.get(r.k) || 0) + r.n));
      const items = [...agg.entries()]
        .map(([k, n]) => ({ k, n }))
        .sort((a, b) => b.n - a.n || (a.k < b.k ? -1 : 1))
        .slice(0, args[1]);
      return { success: true, results: items };
    }
    if (sql.includes("GROUP BY day")) {
      const agg = new Map();
      all.filter((r) => r.day >= from).forEach((r) => agg.set(r.day, (agg.get(r.day) || 0) + r.n));
      const results = [...agg.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map(([day, n]) => ({ day, n }));
      return { success: true, results };
    }
    if (sql.includes("COALESCE(SUM(n), 0)")) {
      const total = all.filter((r) => r.day >= from).reduce((s, r) => s + r.n, 0);
      return { success: true, results: [{ n: total }] };
    }
    throw new Error("unsupported sql " + sql);
  }
}

console.log("\n热度统计");
const db = new StubDB();
const envDb = { ...env, DB: db };
const before2 = env.LINKS.writes;

const h1 = await handle(req("/link?k=magazines/economist/2025-01-04-usa", { ip: "10.0.0.1" }), envDb, T0);
check("带 D1 时仍正常发链", h1.status === 200 && (await h1.json()).ok === true);
check("一次发链记 1 行统计", db.writes === 1, `writes=${db.writes}`);
check("计数走 D1，KV 写不变", env.LINKS.writes === before2, `writes=${env.LINKS.writes}`);

await handle(req("/link?k=magazines/economist/2025-01-04-usa", { ip: "10.0.0.2" }), envDb, T0);
await handle(req("/link?k=magazines/fhm/2025-02-canada", { ip: "10.0.0.3" }), envDb, T0);

const hot = await handle(req("/hot"), envDb, T0);
const hotBody = await hot.json();
check("热榜 200 且公开可读", hot.status === 200 && hot.headers.get("Access-Control-Allow-Origin") === "*");
check("热榜按次数排序", hotBody.items[0].k === "magazines/economist/2025-01-04-usa" && hotBody.items[0].n === 2, JSON.stringify(hotBody.items));
check("热榜带总数", hotBody.total === 3, `total=${hotBody.total}`);

const hotEmpty = await (await handle(req("/hot"), env, T0)).json();
check("没有 D1 时热榜降级为空", hotEmpty.ok === true && hotEmpty.items.length === 0);

console.log("\n配额计数走 D1（KV 零写入）");
const db2 = new StubDB();
const kv2 = new MemoryKV();
const envQ = { ...env, DB: db2, LINKS: kv2 };
await kv2.put("i:magazines/economist/2025-01-04-usa", JSON.stringify({ url: "https://pan.quark.cn/s/aaa", pwd: "" }));
const wq0 = kv2.writes; // 1（链接数据本身）
for (let i = 1; i <= 5; i += 1) {
  const r = await handle(req(K, { ip: "20.0.0.1" }), envQ, T0);
  check(`D1 配额第 ${i} 次放行`, r.status === 200, `status=${r.status}`);
}
const q6 = await handle(req(K, { ip: "20.0.0.1" }), envQ, T0);
check("D1 配额第 6 次被拒", q6.status === 429, `status=${q6.status}`);
check("全程 KV 只有链接数据 1 次写入", kv2.writes === wq0, `writes=${kv2.writes}`);
const boomDb2 = new StubDB();
boomDb2.boom = true;
const boomQ = await handle(req(K, { ip: "20.0.0.2" }), { ...env, DB: boomDb2, LINKS: kv2 }, T0);
check("D1 挂掉时计数回退 KV 仍能发链", boomQ.status === 200 && kv2.writes === wq0 + 1, `status=${boomQ.status} writes=${kv2.writes}`);

const dbBoom = new StubDB();
dbBoom.boom = true;
const boomLink = await handle(req("/link?k=magazines/fhm/2025-02-canada", { ip: "10.0.0.9" }), { ...env, DB: dbBoom }, T0);
check("D1 挂了也不影响发链", boomLink.status === 200 && (await boomLink.json()).ok === true);
const boomHot = await (await handle(req("/hot"), { ...env, DB: dbBoom }, T0)).json();
check("D1 挂了热榜返回空而不是 500", boomHot.ok === true && boomHot.items.length === 0);

const bypassStat = await handle(req("/link?k=magazines/fhm/2025-02-canada&t=" + KEY, { ip: "10.0.0.4" }), { ...envDb, ADMIN_KEY: KEY }, T0);
check("站长豁免不记热度", bypassStat.status === 200 && db.writes === 3, `writes=${db.writes}`);

const statsNoKey = await handle(req("/stats"), envDb, T0);
check("明细接口无密钥 403", statsNoKey.status === 403);
const stats = await handle(req("/stats?t=" + KEY), { ...envDb, ADMIN_KEY: KEY }, T0);
const statsBody = await stats.json();
check("明细带按天趋势", stats.status === 200 && statsBody.daily.length === 1 && statsBody.daily[0].n === 3, JSON.stringify(statsBody.daily));

/* ---------------- 通行证（邀请码兑换） ---------------- */

class PassDB {
  constructor() {
    this.codes = new Map(); // code -> {uses_max, uses_done, days, created_at, note}
    this.passes = new Map(); // pid -> {code, exp, created}
    this.quotas = new Map(); // "day|ip|kind" -> n
    this.writes = 0; // hits 行（复用 recordHit 验证）
    this.hits = new Map(); // "day|k" -> n
  }
  prepare(sql) {
    const self = this;
    const stmt = (args) => ({
      all: async () => self._all(sql, args),
      first: async () => self._first(sql, args),
      run: async () => self._run(sql, args),
    });
    return { bind: (...args) => stmt(args), ...stmt([]) };
  }
  async batch(list) {
    const out = [];
    for (const s of list) out.push(await s.all());
    return out;
  }
  async _first(sql, args) {
    if (sql.includes("FROM quotas")) {
      const n = this.quotas.get(`${args[0]}|${args[1]}|${args[2]}`);
      return n == null ? null : { n };
    }
    if (sql.includes("FROM passes")) {
      const rec = this.passes.get(args[0]);
      return rec ? { exp: rec.exp } : null;
    }
    if (sql.includes("FROM codes WHERE code = ?")) {
      const rec = this.codes.get(args[0]);
      return rec ? { uses_max: rec.uses_max, uses_done: rec.uses_done, days: rec.days } : null;
    }
    throw new Error("unsupported first " + sql);
  }
  async _run(sql, args) {
    if (sql.includes("INSERT INTO quotas")) {
      if (sql.includes("excluded.n")) {
        // 通行证 last_dl 时间戳：VALUES ('ts', ?, 'last_dl', ?)，覆盖写
        this.quotas.set(`ts|${args[0]}|last_dl`, args[1]);
      } else {
        // quotaBump 累加：args = (day, ip, kind)
        const k = `${args[0]}|${args[1]}|${args[2]}`;
        this.quotas.set(k, (this.quotas.get(k) || 0) + 1);
      }
      return { success: true, meta: { changes: 1 } };
    }
    if (sql.includes("DELETE FROM passes")) {
      const isPid = sql.includes("WHERE pid = ?");
      let removed = 0;
      if (isPid) {
        removed = this.passes.delete(args[0]) ? 1 : 0;
      } else {
        [...this.passes.entries()].forEach(([pid, r]) => {
          if (r.code === args[0]) { this.passes.delete(pid); removed += 1; }
        });
      }
      return { success: true, meta: { changes: removed } };
    }
    if (sql.includes("INSERT INTO hits")) {
      const id = `${args[0]}|${args[1]}`;
      this.hits.set(id, (this.hits.get(id) || 0) + 1);
      this.writes += 1;
      return { success: true };
    }
    if (sql.includes("UPDATE codes")) {
      const rec = this.codes.get(args[0]);
      if (!rec || rec.uses_done >= rec.uses_max) return { success: true, meta: { changes: 0 } };
      rec.uses_done += 1;
      return { success: true, meta: { changes: 1 } };
    }
    if (sql.includes("INSERT INTO passes")) {
      this.passes.set(args[0], { code: args[1], exp: args[2], created: args[3] });
      return { success: true, meta: { changes: 1 } };
    }
    if (sql.includes("INSERT INTO codes")) {
      this.codes.set(args[0], { uses_max: args[1], uses_done: 0, days: args[2], created_at: args[3], note: args[4] });
      return { success: true, meta: { changes: 1 } };
    }
    throw new Error("unsupported run " + sql);
  }
  async _all(sql, args) {
    if (sql.includes("GROUP BY k")) {
      const from = args[0];
      const agg = new Map();
      [...this.hits.entries()].forEach(([id, n]) => {
        const [day, k] = id.split("|");
        if (day >= from) agg.set(k, (agg.get(k) || 0) + n);
      });
      const items = [...agg.entries()].map(([k, n]) => ({ k, n })).sort((a, b) => b.n - a.n || (a.k < b.k ? -1 : 1));
      return { success: true, results: items.slice(0, args[1]) };
    }
    if (sql.includes("COALESCE(SUM(n), 0)")) {
      let total = 0;
      [...this.hits.entries()].forEach(([id, n]) => {
        if (id.split("|")[0] >= args[0]) total += n;
      });
      return { success: true, results: [{ n: total }] };
    }
    if (sql.includes("ORDER BY created_at DESC")) {
      const rows = [...this.codes.entries()].map(([code, r]) => ({
        code, uses_max: r.uses_max, uses_done: r.uses_done, days: r.days, created_at: r.created_at, note: r.note,
      })).sort((a, b) => b.created_at - a.created_at).slice(0, 200);
      return { success: true, results: rows };
    }
    if (sql.includes("COUNT(*)")) {
      return { success: true, results: [{ n: this.passes.size }] };
    }
    throw new Error("unsupported all " + sql);
  }
}

console.log("\n通行证（邀请码兑换）");
const pdb = new PassDB();
const penv = { ...env, DB: pdb, ADMIN_KEY: KEY };

const genNoKey = await handle(req("/gen"), penv, T0);
check("发码接口无密钥 403", genNoKey.status === 403);

const gen = await (await handle(req(`/gen?t=${KEY}&n=5&uses=1&days=90&note=测试`), penv, T0)).json();
check("发码一次出 5 个", gen.ok === true && gen.codes.length === 5, JSON.stringify(gen));
check("码格式：12 位无易混字符", gen.codes.every((c) => /^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{12}$/.test(c)));

const gen2 = await (await handle(req(`/gen?t=${KEY}&n=1&uses=2`), penv, T0)).json();
const sharedCode = gen2.codes[0];

const redeemBad = await handle(req("/redeem?code=NOPECODE", { ip: "20.0.0.1" }), penv, T0);
check("无效码 404", redeemBad.status === 404 && (await redeemBad.json()).reason === "bad_code");

const redeem1 = await (await handle(req("/redeem?code=" + gen.codes[0], { ip: "20.0.0.1" }), penv, T0)).json();
check("有效码兑换成功", redeem1.ok === true && /^[a-f0-9]{32}$/.test(redeem1.pid), JSON.stringify(redeem1));
check("有效期 90 天", redeem1.exp - T0 === 90 * 86400000, `${redeem1.exp - T0}`);

const redeemAgain = await handle(req("/redeem?code=" + gen.codes[0], { ip: "20.0.0.2" }), penv, T0);
check("一次性码二次兑换 409", redeemAgain.status === 409 && (await redeemAgain.json()).reason === "code_used");

const r1 = await (await handle(req("/redeem?code=" + sharedCode, { ip: "20.0.0.3" }), penv, T0)).json();
const r2 = await (await handle(req("/redeem?code=" + sharedCode, { ip: "20.0.0.4" }), penv, T0)).json();
const r3 = await handle(req("/redeem?code=" + sharedCode, { ip: "20.0.0.5" }), penv, T0);
check("限 2 次的码前两次成功", r1.ok === true && r2.ok === true);
check("限 2 次的码第三次 409", r3.status === 409);

let tryLimited = false;
for (let i = 0; i < 6; i += 1) {
  const r = await handle(req("/redeem?code=BADCODEX" + "234567"[i], { ip: "20.0.0.6" }), penv, T0);
  tryLimited = r.status === 429 && (await r.json()).reason === "try_limit";
}
check("同 IP 连错 5 次后被 429", tryLimited === true);

const passOk = await (await handle(req("/pass?p=" + redeem1.pid), penv, T0)).json();
check("查通行证状态有效", passOk.ok === true && passOk.valid === true);
const passBad = await (await handle(req("/pass?p=" + "0".repeat(32)), penv, T0)).json();
check("查不存在的通行证", passBad.valid === false);

const hitsBefore = pdb.writes;
const linkPass = await (await handle(req("/link?k=magazines/economist/2025-01-04-usa&p=" + redeem1.pid, { ip: "20.0.0.7" }), penv, T0)).json();
check("通行证下载成功且标记 pass", linkPass.ok === true && linkPass.pass === true, JSON.stringify(linkPass));
check("通行证下载不占配额（used=0）", linkPass.used === 0);
check("通行证下载热度照记", pdb.writes === hitsBefore + 1, `writes=${pdb.writes}`);

// 通行证防滥用：最小间隔 + 每日上限 + 吊销
const rateResp = await handle(req("/link?k=magazines/economist/2025-01-04-usa&p=" + redeem1.pid, { ip: "20.0.0.9" }), penv, T0);
check("通行证连点第二下 429 rate", rateResp.status === 429 && (await rateResp.json()).reason === "rate");

const lenv = { ...penv, PASS_MIN_INTERVAL_MS: "0", PASS_DAILY_LIMIT: "2" };
const d1 = await (await handle(req("/link?k=magazines/economist/2025-01-04-usa&p=" + redeem1.pid, { ip: "20.0.0.10" }), lenv, T0 + 6000)).json();
check("放宽间隔后通行证正常 + 返回当日用量", d1.ok === true && d1.passUsed === 2 && d1.passLimit === 2, JSON.stringify(d1));
const d2 = await handle(req("/link?k=magazines/economist/2025-01-04-usa&p=" + redeem1.pid, { ip: "20.0.0.10" }), lenv, T0 + 12000);
check("通行证每日上限 429 pass_limit", d2.status === 429 && (await d2.json()).reason === "pass_limit");

let normalLimit = false;
const tmpEnv = { ...env, DB: pdb, ADMIN_KEY: KEY };
for (let i = 1; i <= 6; i += 1) {
  const r = await handle(req("/link?k=magazines/economist/2025-01-04-usa&p=" + "f".repeat(32), { ip: "20.0.0.8" }), tmpEnv, T0);
  const b = await r.json();
  if (i === 6) normalLimit = r.status === 429 && b.reason === "limit";
}
check("无效通行证仍按游客配额", normalLimit === true);

const codesList = await (await handle(req(`/codes?t=${KEY}`), penv, T0)).json();
check("码况列表含使用进度", codesList.ok === true && codesList.codes[0].uses.includes("/") && codesList.passes >= 3, JSON.stringify(codesList.codes && codesList.codes[0]));

const revNoKey = await handle(req("/revoke?pid=" + redeem1.pid), penv, T0);
check("吊销接口无密钥 403", revNoKey.status === 403);
const rev = await (await handle(req(`/revoke?t=${KEY}&pid=` + redeem1.pid), penv, T0)).json();
check("吊销通行证成功", rev.ok === true && rev.removed === 1, JSON.stringify(rev));
const passAfter = await (await handle(req("/pass?p=" + redeem1.pid), penv, T0)).json();
check("吊销后通行证失效", passAfter.valid === false);
const revCode = await (await handle(req(`/revoke?t=${KEY}&code=` + sharedCode), penv, T0)).json();
check("按邀请码批量吊销", revCode.ok === true && revCode.removed >= 1, JSON.stringify(revCode));
const r2after = await (await handle(req("/pass?p=" + r1.pid), penv, T0)).json();
check("批量吊销后该码通行证失效", r2after.valid === false);

const redeemNoDb = await handle(req("/redeem?code=" + gen.codes[1]), env, T0);
check("无 D1 时兑换 503", redeemNoDb.status === 503);

console.log(`\n结果：${pass} 通过，${fail} 失败`);
if (fail) process.exit(1);
