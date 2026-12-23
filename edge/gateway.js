// Cloudflare Worker。lod-api.tanabata-inst.com で、SPARQL と MCP への要求を Lambda へ中継する。
//
// 認証なしで公開するための守りは、ここと Lambda の両方に置く。
//   - IP ごとの回数を数え、多すぎる相手をしばらく断る（SPARQL と MCP で別に数える）
//   - Lambda に届ける前に断れるもの（知らないパス、使わないメソッド、大きすぎる本文）はここで断る
//   - Lambda は、合い言葉（x-origin-secret）の無い呼び出しを断る。ここを通らない近道を塞ぐため
// 無料プランでは1日10万回で止まる。止まるのは SPARQL と MCP だけで、URI のページは別の経路にある。
//
// データごとに Lambda を分けてあり、パスの頭（/work-rules/、/extinct-media/）で送り先を決める。回数は、データをまたいで IP ごとに数える。
//
// 環境: BACKEND（就業規則の Lambda の URL）、BACKEND_EXTINCT_MEDIA（絶滅メディアの Lambda の URL）、ORIGIN_SECRET、
//       SPARQL_LIMIT・MCP_LIMIT（回数制限）

const SITE = 'https://lod.tanabata-inst.com/';
// データの名前 → Lambda の URL を持つ環境変数
const DATASETS = { 'work-rules': 'BACKEND', 'extinct-media': 'BACKEND_EXTINCT_MEDIA' };
const MAX_BODY = 60000;
const TIMEOUT_MS = 28000;
const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-methods': 'GET, POST, OPTIONS',
  'access-control-allow-headers': 'Accept, Content-Type, Mcp-Session-Id, Mcp-Protocol-Version, Mcp-Method, Mcp-Name',
  'access-control-max-age': '86400',
};
// Lambda に渡すヘッダー。IP アドレスや Cookie は渡さない
const PASS = ['accept', 'content-type', 'mcp-session-id', 'mcp-protocol-version', 'mcp-method', 'mcp-name'];
const ENDPOINTS = {
  sparql: { methods: ['GET', 'POST'], limit: 'SPARQL_LIMIT' },
  mcp: { methods: ['POST'], limit: 'MCP_LIMIT' },
  health: { methods: ['GET'], limit: 'SPARQL_LIMIT' },
};
const ROUTES = Object.fromEntries(
  Object.entries(DATASETS).flatMap(([name, backend]) =>
    Object.entries(ENDPOINTS).map(([end, rule]) => [`/${name}/${end}`, { ...rule, name, backend }])),
);

const say = (status, text, headers = {}) =>
  new Response(text, { status, headers: { 'content-type': 'text/plain; charset=utf-8', ...CORS, ...headers } });

// IPv6 は1人が /64 をまるごと使えるので、前半の4つの組で数える
export function clientKey(ip) {
  if (!ip.includes(':')) return ip;
  const [head, tail] = ip.split('::');
  const left = head ? head.split(':') : [];
  const right = tail ? tail.split(':') : [];
  const zeros = ip.includes('::') ? Array(Math.max(0, 8 - left.length - right.length)).fill('0') : [];
  return [...left, ...zeros, ...right].slice(0, 4).map((x) => parseInt(x, 16).toString(16)).join(':');
}

// 本文を、上限を超えた時点で読むのをやめながら受け取る。超えたら null
async function readBody(request) {
  const chunks = [];
  let size = 0;
  for await (const chunk of request.body ?? []) {
    size += chunk.length;
    if (size > MAX_BODY) return null;
    chunks.push(chunk);
  }
  return new Blob(chunks).arrayBuffer();
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const route = Object.hasOwn(ROUTES, url.pathname) ? ROUTES[url.pathname] : null;
    if (!route) return url.pathname === '/' ? Response.redirect(SITE, 302) : say(404, 'Not Found');
    // まだ送り先を設定していないデータ
    if (!env[route.backend]) return say(503, '準備中です。');
    if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS });
    if (!route.methods.includes(request.method)) {
      return say(405, 'Method Not Allowed', { allow: [...route.methods, 'OPTIONS'].join(', ') });
    }
    // ブラウザで開いたときは入力画面へ
    const accept = request.headers.get('accept') ?? '';
    if (url.pathname.endsWith('/sparql') && request.method === 'GET' && !url.searchParams.has('query') && accept.includes('text/html')) {
      return Response.redirect(`${SITE}${route.name}/sparql.html`, 303);
    }

    const { success } = await env[route.limit].limit({ key: clientKey(request.headers.get('cf-connecting-ip') ?? '') });
    if (!success) return say(429, '回数が多すぎます。1分ほど待ってからお試しください。', { 'retry-after': '60' });

    let body;
    if (request.method === 'POST') {
      body = await readBody(request);
      if (body === null) return say(413, '本文が長すぎます。');
    }
    const headers = new Headers({ 'x-origin-secret': env.ORIGIN_SECRET });
    for (const name of PASS) if (request.headers.has(name)) headers.set(name, request.headers.get(name));
    let res;
    try {
      res = await fetch(new URL(url.pathname + url.search, env[route.backend]), {
        method: request.method, headers, body, redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch {
      return say(504, '応答がありませんでした。しばらくしてからお試しください。');
    }
    // Lambda の同時実行の上限に達したとき
    if (res.status === 429) return say(429, 'ただいま混み合っています。少し待ってからお試しください。', { 'retry-after': '10' });
    if (res.status === 403) return say(502, 'Bad Gateway'); // 合い言葉の食い違い。設定の誤り
    const out = new Headers(CORS);
    for (const name of ['content-type', 'allow']) if (res.headers.has(name)) out.set(name, res.headers.get(name));
    out.set('x-content-type-options', 'nosniff');
    out.set('cache-control', 'no-store');
    return new Response(res.body, { status: res.status, headers: out });
  },
};
