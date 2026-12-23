import { readFileSync, existsSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const handler = new Function(readFileSync(new URL('./router.js', import.meta.url), 'utf8') + ';return handler;')();
const go = (uri, accept, querystring = {}, method = 'GET') =>
  handler({ request: { uri, method, querystring, headers: accept ? { accept: { value: accept } } : {} } });
const W = '/work-rules/';
const BROWSER = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8';

test('URI は求める形式の文書へ 303 で送る', () => {
  for (const [accept, ext] of [[BROWSER, '.html'], [undefined, '.html'], ['*/*', '.html'], ['text/turtle', '.ttl'],
    ['application/ld+json', '.jsonld'], ['text/html;q=0.5, text/turtle', '.ttl'], ['text/turtle;q=0, text/html;q=0.1', '.html']]) {
    const r = go(W + 'term/c050', accept);
    assert.equal(r.statusCode, 303);
    assert.equal(r.headers.location.value, W + 'term/c050' + ext);
  }
});
test('名前に点を含む URI も、文書と取り違えない', () => {
  assert.equal(go(W + 'file/r07-12.pdf', BROWSER).headers.location.value, W + 'file/r07-12.pdf.html');
});
test('文書と表紙はそのまま通す', () => {
  assert.equal(go('/', BROWSER).uri, '/index.html');
  assert.equal(go(W, BROWSER).uri, W + 'index.html');
  assert.equal(go('/work-rules', BROWSER).headers.location.value, W);
  for (const u of ['term/c050.ttl', 'data.ttl', 'style.css']) assert.equal(go(W + u, BROWSER).uri, W + u);
});
test('エンドポイントに似た URL を開くと、入力画面へ送る', () => {
  assert.equal(go(W + 'sparql', BROWSER).headers.location.value, W + 'sparql.html');
});
test('合い言葉を差し込んだデータは、合い言葉が無いと 401。ほかのデータと表紙には影響しない', () => {
  const src = readFileSync(new URL('./router.js', import.meta.url), 'utf8');
  assert.ok(src.includes('{/*GATE*/}'));
  const want = 'Basic ' + Buffer.from('u:p').toString('base64');
  const gated = new Function(src.replace('/*GATE*/', `'extinct-media': '${want}'`) + ';return handler;')();
  const ask = (uri, auth) => gated({ request: { uri, method: 'GET', querystring: {},
    headers: auth ? { authorization: { value: auth } } : {} } });
  for (const u of ['/extinct-media', '/extinct-media/', '/extinct-media/item/1', '/extinct-media/data.ttl', '/extinct-media/webmcp.js']) {
    for (const bad of [undefined, 'Basic ' + Buffer.from('u:x').toString('base64'), want + 'x', 'basic']) {
      const r = ask(u, bad);
      assert.equal(r.statusCode, 401, u);
      assert.match(r.headers['www-authenticate'].value, /^Basic /);
      assert.equal(r.headers['cache-control'].value, 'no-store');
    }
  }
  assert.equal(ask('/extinct-media/', want).uri, '/extinct-media/index.html');
  assert.equal(ask('/extinct-media/item/1', want).statusCode, 303);
  assert.equal(ask('/extinct-media/data.ttl', want).uri, '/extinct-media/data.ttl');
  assert.equal(ask(W + 'term/c050').statusCode, 303);
  assert.equal(ask('/').uri, '/index.html');
  assert.equal(ask('/llms.txt').uri, '/llms.txt');
  // 差し込まなければ、何も求めない
  assert.equal(go('/extinct-media/').uri, '/extinct-media/index.html');
});
test('大きさは CloudFront Functions の上限 10KB に収まる', () => {
  assert.ok(readFileSync(new URL('./router.js', import.meta.url)).length < 10240);
});
test('データの中のすべての URI に、3つの形式の文書がある', { skip: !existsSync(new URL('../site/dist/uris.json', import.meta.url)) }, () => {
  const uris = JSON.parse(readFileSync(new URL('../site/dist/uris.json', import.meta.url), 'utf8'));
  assert.ok(uris.length > 1300);
  for (const u of uris) for (const a of [BROWSER, 'text/turtle', 'application/ld+json']) {
    const to = go(new URL(u).pathname, a).headers.location.value;
    assert.ok(existsSync(new URL('../site/dist' + to, import.meta.url)), to);
  }
});
