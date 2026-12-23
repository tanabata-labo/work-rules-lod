// 公開している口を、外から通しで確かめる（配信の後と、毎日）。読むだけで、何も書き換えない。
//
//   URI のページと形式の振り分け / SPARQL / MCP（名乗り・道具の一覧・呼び出し）/ ブラウザからの呼び出しの許可（CORS）
//
// データが2つ以上あるときは、それぞれの口が自分のデータを返すこと（取り違えていないこと）も確かめる。
// 使い方: node --test e2e/smoke.mjs
// 環境変数: SMOKE_DATASETS（確かめるデータ。既定は work-rules）、SMOKE_PENDING（まだ送り先の無いデータ。503 を確かめる）、
//           SMOKE_SITE・SMOKE_API（確かめる先。既定は本番）
import test from 'node:test';
import assert from 'node:assert/strict';

const SITE = process.env.SMOKE_SITE ?? 'https://lod.tanabata-inst.com';
const API = process.env.SMOKE_API ?? 'https://lod-api.tanabata-inst.com';
const list = (s) => (s ?? '').split(',').map((x) => x.trim()).filter(Boolean);
const DATASETS = list(process.env.SMOKE_DATASETS ?? 'work-rules');
const PENDING = list(process.env.SMOKE_PENDING);
// データごとの、サーバの名乗りと、必ず当たる検索の語
const KNOWN = {
  'work-rules': { server: 'work-rules-lod', query: '年次有給休暇' },
  'extinct-media': { server: 'extinct-media-lod', query: 'VHS' },
};

async function rpc(dataset, method, params = {}) {
  const res = await fetch(`${API}/${dataset}/mcp`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
  });
  assert.equal(res.status, 200, `${dataset} の MCP が ${res.status} を返した`);
  const data = await res.json();
  assert.equal(data.error, undefined, JSON.stringify(data.error));
  return data.result;
}

for (const dataset of DATASETS) {
  const known = KNOWN[dataset];
  const base = `${SITE}/${dataset}/`;

  test(`${dataset}: MCP が名乗り、道具を並べ、検索が自分のデータの URI を返す`, async () => {
    const init = await rpc(dataset, 'initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'smoke', version: '1' } });
    assert.equal(init.serverInfo.name, known.server, '別のデータのサーバにつながっている');
    const names = (await rpc(dataset, 'tools/list')).tools.map((t) => t.name);
    for (const n of ['search', 'dereference', 'run_sparql']) assert.ok(names.includes(n), `道具 ${n} が無い`);
    const r = await rpc(dataset, 'tools/call', { name: 'search', arguments: { query: known.query } });
    assert.notEqual(r.isError, true, JSON.stringify(r.content).slice(0, 300));
    const uris = [...JSON.stringify(r).matchAll(/https:\/\/lod\.tanabata-inst\.com\/[a-z-]+\//g)].map((m) => m[0]);
    assert.ok(uris.length > 0, '検索が何も返さない');
    assert.ok(uris.every((u) => u === `https://lod.tanabata-inst.com/${dataset}/`), `ほかのデータの URI が混ざっている: ${[...new Set(uris)]}`);
  });

  test(`${dataset}: SPARQL が答える`, async () => {
    const q = encodeURIComponent('SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }');
    const res = await fetch(`${API}/${dataset}/sparql?query=${q}`, { headers: { accept: 'application/sparql-results+json' } });
    assert.equal(res.status, 200);
    const n = Number((await res.json()).results.bindings[0].n.value);
    assert.ok(n > 1000, `トリプルが少なすぎる: ${n}`);
  });

  test(`${dataset}: URI を開くとページが返り、形式を指定すると Turtle が返る`, async () => {
    const r = await rpc(dataset, 'tools/call', { name: 'search', arguments: { query: known.query } });
    const uri = JSON.stringify(r).match(new RegExp(`https://lod\\.tanabata-inst\\.com/${dataset}/[A-Za-z0-9/_.-]+`))[0];
    const at = uri.replace('https://lod.tanabata-inst.com', SITE);
    const html = await fetch(at, { headers: { accept: 'text/html' } });
    assert.equal(html.status, 200, `${at} が ${html.status}`);
    assert.match(html.headers.get('content-type'), /text\/html/);
    const ttl = await fetch(at, { headers: { accept: 'text/turtle' } });
    assert.equal(ttl.status, 200);
    assert.match(ttl.headers.get('content-type'), /text\/turtle/);
    assert.ok((await ttl.text()).length > 100);
    const top = await fetch(base);
    assert.equal(top.status, 200);
  });

  test(`${dataset}: ブラウザのページから MCP を呼べる（CORS）`, async () => {
    const res = await fetch(`${API}/${dataset}/mcp`, {
      method: 'OPTIONS',
      headers: { origin: SITE, 'access-control-request-method': 'POST', 'access-control-request-headers': 'content-type' },
    });
    assert.equal(res.status, 204);
    assert.equal(res.headers.get('access-control-allow-origin'), '*');
    assert.match(res.headers.get('access-control-allow-headers') ?? '', /content-type/i);
  });
}

for (const dataset of PENDING) {
  test(`${dataset}: まだ送り先が無いので、準備中と答える`, async () => {
    const res = await fetch(`${API}/${dataset}/mcp`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' });
    assert.equal(res.status, 503);
  });
}
