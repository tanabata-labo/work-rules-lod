// webmcp.js を、ブラウザの代わりの小さな足場で動かして確かめる。
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const code = readFileSync(new URL('./webmcp.js', import.meta.url), 'utf8');
const TOOLS = [
  { name: 'search', description: '探す', inputSchema: { type: 'object', properties: { query: { type: 'string' } }, required: ['query'] } },
  { name: 'dereference', description: '引く', inputSchema: { type: 'object', properties: { uri: { type: 'string' } } } },
];

async function run({ where, fail, reply }) {
  const registered = [], sent = [];
  const host = { registerTool: async (tool, options) => { if (fail === tool.name) throw new Error('InvalidStateError'); registered.push({ tool, options }); } };
  const window = {}, document = { currentScript: { dataset: { endpoint: 'https://api.test/x/mcp', prefix: 'x' } } }, navigator = {};
  if (where === 'toolManager') window.toolManager = host;
  if (where === 'document') document.modelContext = host;
  if (where === 'navigator') navigator.modelContext = host;
  const fetch = async (url, init) => {
    const body = JSON.parse(init.body);
    sent.push({ url, ...init, body });
    const result = body.method === 'tools/list' ? { tools: TOOLS } : reply(body.params);
    return { ok: true, status: 200, json: async () => ({ jsonrpc: '2.0', id: body.id, result }) };
  };
  new Function('window', 'document', 'navigator', 'fetch', code)(window, document, navigator, fetch);
  for (let i = 0; i < 20 && window.lodWebMCP.status === 'loading'; i++) await new Promise((r) => setTimeout(r, 5));
  return { state: window.lodWebMCP, registered, sent };
}

for (const where of ['toolManager', 'document', 'navigator']) {
  test(`${where} に道具を登録し、呼ばれたら MCP サーバへ中継する`, async () => {
    const { state, registered, sent } = await run({ where, reply: (p) => ({ content: [{ type: 'text', text: JSON.stringify({ got: p }) }], isError: false }) });
    assert.equal(state.status, 'ready');
    assert.deepEqual(state.tools, ['x_search', 'x_dereference']);
    const { tool, options } = registered[0];
    // Chrome の形（平ら）と草案の形（naturalLanguageProperties の中）の両方で読める
    assert.equal(tool.description, '探す');
    assert.equal(tool.naturalLanguageProperties.description, '探す');
    assert.deepEqual(tool.naturalLanguageProperties.inputSchema.required, ['query']);
    assert.ok(tool.naturalLanguageProperties.outputSchema && tool.annotations.readOnlyHint);
    assert.ok(options.signal instanceof AbortSignal);
    const out = await tool.execute({ query: 'Hi8' }, { signal: new AbortController().signal });
    assert.deepEqual(out, { got: { name: 'search', arguments: { query: 'Hi8' } } });
    assert.equal(sent.at(-1).url, 'https://api.test/x/mcp');
    assert.equal(sent.at(-1).headers.accept, 'application/json, text/event-stream');
  });
}
test('道具の誤りは、文面をそのまま投げる', async () => {
  const { registered } = await run({ where: 'document', reply: () => ({ content: [{ type: 'text', text: 'search で探してください。' }], isError: true }) });
  assert.deepEqual(await registered[1].tool.execute({ uri: 'x' }), { isError: true, error: 'search で探してください。' });
});
test('途中で登録に失敗したら、登録できた分も外す', async () => {
  const { state, registered } = await run({ where: 'document', fail: 'x_dereference', reply: () => ({}) });
  assert.equal(state.status, 'failed');
  assert.deepEqual(state.tools, []);
  assert.equal(registered[0].options.signal.aborted, true);
});
test('対応していないブラウザでは、何もしない', async () => {
  const { state, sent } = await run({ where: 'none', reply: () => ({}) });
  assert.equal(state.status, 'unsupported');
  assert.equal(sent.length, 0);
});
