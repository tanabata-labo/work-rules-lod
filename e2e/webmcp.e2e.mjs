// WebMCP を、本物の Chrome で通しで確かめる。
//
//   ページ（site/dist）→ webmcp.js → MCP サーバ（手元で起動）→ ブラウザに登録された道具 → 道具を呼ぶ
//
// 先に site/build_site.py でページを作っておく。Chrome は入っているものを使う（playwright-core はブラウザを落とさない）。
// 本番の MCP の URL への通信は、手元のサーバに差し替える（外には出ない）。
// WebMCP は仕様が動いているので、Chrome の版で口が変わったら、このテストが先に落ちて知らせる。
//
// 環境変数: E2E_DATASET（パスの頭）、E2E_PREFIX（道具の名前の頭）、E2E_APP（uvicorn に渡すアプリ）、E2E_QUERY（検索の語）
import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const DATASET = process.env.E2E_DATASET ?? 'work-rules';
const PREFIX = process.env.E2E_PREFIX ?? 'work_rules';
const APP = process.env.E2E_APP ?? 'work_rules_lod.app:create_app';
const QUERY = process.env.E2E_QUERY ?? '年次有給休暇';
const API = `https://lod-api.tanabata-inst.com/${DATASET}/`;
const MCP_PORT = 18766;
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8' };

let mcp, site, siteUrl;

async function rpc(method, params = {}) {
  const res = await fetch(`http://127.0.0.1:${MCP_PORT}/${DATASET}/mcp`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
  });
  return (await res.json()).result;
}

before(async () => {
  const env = { ...process.env };
  delete env.ORIGIN_SECRET; // 手元では、中継を通さずに呼ぶ
  mcp = spawn('uv', ['run', '--frozen', 'uvicorn', '--factory', APP, '--port', String(MCP_PORT), '--log-level', 'warning'], {
    cwd: join(ROOT, 'server'), env, stdio: 'ignore', shell: process.platform === 'win32',
  });
  for (let i = 0; ; i++) {
    try { if ((await rpc('tools/list')).tools.length) break; } catch { /* まだ起きていない */ }
    if (i > 120) throw new Error('MCP サーバが起きない');
    await new Promise((r) => setTimeout(r, 500));
  }
  // URI の振り分け（CloudFront Function）の代わり。拡張子の無いパスは .html を返す
  site = createServer(async (req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^[\\/]+/, '');
    for (const p of [path, `${path}.html`, join(path, 'index.html')]) {
      try {
        const body = await readFile(join(ROOT, 'site', 'dist', p));
        res.writeHead(200, { 'content-type': TYPES[extname(p)] ?? 'application/octet-stream' });
        return res.end(body);
      } catch { /* 次の候補 */ }
    }
    res.writeHead(404).end();
  });
  await new Promise((r) => site.listen(0, '127.0.0.1', r));
  siteUrl = `http://localhost:${site.address().port}/${DATASET}/`; // localhost は安全な文脈として扱われる
});

after(async () => {
  site?.close();
  if (!mcp) return;
  if (process.platform === 'win32') spawn('taskkill', ['/pid', String(mcp.pid), '/T', '/F'], { stdio: 'ignore' });
  else mcp.kill();
});

async function open(args) {
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  let calls = 0;
  await page.route(`${API}**`, async (route) => {
    calls++;
    const url = route.request().url().replace('https://lod-api.tanabata-inst.com', `http://127.0.0.1:${MCP_PORT}`);
    await route.fulfill({ response: await route.fetch({ url }) });
  });
  await page.goto(siteUrl);
  await page.waitForFunction(() => window.lodWebMCP && window.lodWebMCP.status !== 'loading', null, { timeout: 30_000 });
  return { browser, page, errors, calls: () => calls };
}

test('WebMCP に対応した Chrome では、MCP と同じ道具がブラウザに登録され、呼ぶと答えが返る', async () => {
  const { browser, page, errors } = await open(['--enable-features=WebMCP']);
  try {
    const expected = (await rpc('tools/list')).tools.map((t) => `${PREFIX}_${t.name}`);
    const state = await page.evaluate(() => window.lodWebMCP);
    assert.equal(state.status, 'ready', `登録に失敗: ${state.error}`);
    assert.deepEqual(state.tools, expected);

    // ブラウザの側から見えている道具（ページの申告ではなく、ブラウザに聞く）
    const seen = await page.evaluate(async () => (await document.modelContext.getTools()).map((t) => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })));
    assert.deepEqual(seen.map((t) => t.name).sort(), [...expected].sort());
    assert.ok(seen.every((t) => t.description && t.inputSchema), '説明と引数の形が渡っている');

    // ブラウザの口から道具を呼ぶ。ページが MCP に問い合わせ、答えを返す
    const out = await page.evaluate(async ([name, query]) => {
      const tools = await document.modelContext.getTools();
      const tool = tools.find((t) => t.name === name);
      const r = await document.modelContext.executeTool(tool, { query });
      return typeof r === 'string' ? r : JSON.stringify(r);
    }, [`${PREFIX}_search`, QUERY]);
    assert.match(out, /"uri"/, `検索の答えに URI が無い: ${out.slice(0, 300)}`);
    assert.ok(out.includes(QUERY), '検索の語に合うものが返っている');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('道具が誤りを返したら、その文面がブラウザの側まで届く（AI が直して呼び直せる）', async () => {
  const { browser, page } = await open(['--enable-features=WebMCP']);
  try {
    const out = await page.evaluate(async (name) => {
      const tool = (await document.modelContext.getTools()).find((t) => t.name === name);
      const r = await document.modelContext.executeTool(tool, { uri: 'https://lod.tanabata-inst.com/nothing-here' });
      return typeof r === 'string' ? r : JSON.stringify(r);
    }, `${PREFIX}_dereference`);
    const r = JSON.parse(out);
    assert.equal(r.isError, true, out.slice(0, 300));
    assert.ok(r.error.length > 20, `誤りの文面が届いていない: ${out.slice(0, 300)}`);
  } finally {
    await browser.close();
  }
});

test('WebMCP に対応していないブラウザでは、何もしない（通信もしない）', async () => {
  const { browser, page, errors, calls } = await open([]);
  try {
    const state = await page.evaluate(() => window.lodWebMCP);
    assert.equal(state.status, 'unsupported');
    assert.equal(calls(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
