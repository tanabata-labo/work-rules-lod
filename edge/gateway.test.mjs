import test from 'node:test';
import assert from 'node:assert/strict';
import gateway, { clientKey } from './gateway.js';

const API = 'https://lod-api.tanabata-inst.com';
function setup({ allow = true, reply = () => new Response('ok', { headers: { 'content-type': 'text/csv', 'set-cookie': 'x=1' } }) } = {}) {
  const sent = [], keys = [];
  const limiter = (name) => ({ limit: async ({ key }) => { keys.push(name + ' ' + key); return { success: allow }; } });
  globalThis.fetch = async (url, init) => { sent.push({ url: String(url), ...init }); return reply(); };
  const env = { BACKEND: 'https://abc.lambda-url.test/', BACKEND_EXTINCT_MEDIA: 'https://xyz.lambda-url.test/', ORIGIN_SECRET: 's3cret', SPARQL_LIMIT: limiter('sparql'), MCP_LIMIT: limiter('mcp') };
  const go = (path, init = {}) => gateway.fetch(new Request(API + path, { ...init, headers: { 'cf-connecting-ip': '192.0.2.1', ...init.headers } }), env);
  return { go, sent, keys };
}

test('問い合わせを中継する。合い言葉を付け、IP・Cookie・偽の合い言葉は渡さない', async () => {
  const { go, sent, keys } = setup();
  const r = await go('/work-rules/sparql?query=ASK%7B%7D', { headers: { accept: 'text/csv', cookie: 'a=b', 'x-origin-secret': 'fake', 'x-forwarded-for': '1.1.1.1' } });
  assert.equal(r.status, 200);
  assert.equal(sent[0].url, 'https://abc.lambda-url.test/work-rules/sparql?query=ASK%7B%7D');
  assert.deepEqual(Object.fromEntries(sent[0].headers), { accept: 'text/csv', 'x-origin-secret': 's3cret' });
  assert.equal(r.headers.get('access-control-allow-origin'), '*');
  assert.equal(r.headers.get('set-cookie'), null);
  assert.deepEqual(keys, ['sparql 192.0.2.1']);
});
test('多すぎる相手は、Lambda に届けずに断る', async () => {
  const { go, sent } = setup({ allow: false });
  const r = await go('/work-rules/mcp', { method: 'POST', body: '{}' });
  assert.equal(r.status, 429);
  assert.equal(r.headers.get('access-control-allow-origin'), '*');
  assert.equal(sent.length, 0);
});
test('断れるものは、回数を数える前に断る', async () => {
  const { go, sent, keys } = setup();
  assert.equal((await go('/')).status, 302);
  for (const p of ['/x', '/work-rules/sparql/', '/toString', '/work-rules/../etc']) assert.equal((await go(p)).status, 404, p);
  assert.equal((await go('/work-rules/mcp')).status, 405);
  assert.equal((await go('/work-rules/sparql', { method: 'DELETE' })).status, 405);
  assert.equal((await go('/work-rules/mcp', { method: 'OPTIONS' })).status, 204);
  assert.equal((await go('/work-rules/sparql', { headers: { accept: 'text/html' } })).headers.get('location'), 'https://lod.tanabata-inst.com/work-rules/sparql.html');
  assert.equal(sent.length + keys.length, 0);
});
test('大きすぎる本文を断る', async () => {
  const { go, sent } = setup();
  assert.equal((await go('/work-rules/sparql', { method: 'POST', body: 'a'.repeat(60001) })).status, 413);
  assert.equal((await go('/work-rules/sparql', { method: 'POST', body: 'a'.repeat(60000) })).status, 200);
  assert.equal(sent[0].body.byteLength, 60000);
});
test('Lambda の混雑・設定の誤り・無応答を、分かる形で返す', async () => {
  const status = async (reply) => (await setup({ reply }).go('/work-rules/sparql?query=x')).status;
  assert.equal(await status(() => new Response('{}', { status: 429 })), 429);
  assert.equal(await status(() => new Response('Forbidden', { status: 403 })), 502);
  assert.equal(await status(() => { throw new Error('timeout'); }), 504);
  assert.equal(await status(() => new Response('誤り', { status: 400 })), 400);
});
test('IPv6 は /64 ごとに数える', () => {
  assert.equal(clientKey('2001:db8:1:2:aaaa::1'), '2001:db8:1:2');
  assert.equal(clientKey('2001:0db8:1:2:bbbb:0:0:9'), '2001:db8:1:2');
  assert.equal(clientKey('2001:db8::1'), '2001:db8:0:0');
  assert.equal(clientKey('::1'), '0:0:0:0');
});
test('データごとに、別の Lambda へ送る', async () => {
  const { go, sent, keys } = setup();
  assert.equal((await go('/extinct-media/mcp', { method: 'POST', body: '{}' })).status, 200);
  assert.equal((await go('/work-rules/mcp', { method: 'POST', body: '{}' })).status, 200);
  assert.deepEqual(sent.map((s) => s.url), ['https://xyz.lambda-url.test/extinct-media/mcp', 'https://abc.lambda-url.test/work-rules/mcp']);
  assert.deepEqual(keys, ['mcp 192.0.2.1', 'mcp 192.0.2.1']);
  assert.equal((await go('/extinct-media/sparql', { headers: { accept: 'text/html' } })).headers.get('location'), 'https://lod.tanabata-inst.com/extinct-media/sparql.html');
  assert.equal((await go('/extinct-media/mcp')).status, 405);
  assert.equal((await go('/other/mcp', { method: 'POST', body: '{}' })).status, 404);
});
test('送り先を設定していないデータは、準備中と答える', async () => {
  const sent = [];
  globalThis.fetch = async (url) => { sent.push(String(url)); return new Response('ok'); };
  const env = { BACKEND: 'https://abc.lambda-url.test/', ORIGIN_SECRET: 's', SPARQL_LIMIT: { limit: async () => ({ success: true }) }, MCP_LIMIT: { limit: async () => ({ success: true }) } };
  const r = await gateway.fetch(new Request(API + '/extinct-media/health'), env);
  assert.equal(r.status, 503);
  assert.equal(sent.length, 0);
});
