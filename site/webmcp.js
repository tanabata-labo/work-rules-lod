// WebMCP。このサイトを開いているブラウザの中の AI に、データを引く道具を渡す。
//
// 道具の中身は公開の MCP サーバ（data-endpoint）にあり、ここでは一覧を取って登録し、呼ばれたら中継するだけ。
// だから、MCP の道具を直せば、ここも同じに変わる。
//
// WebMCP は仕様が固まっていない（2026年12月）。Chrome の文書は document.modelContext.registerTool に
// { name, description, inputSchema, … } を渡す形、W3C の草案は window.toolManager.registerTool に
// { name, naturalLanguageProperties: { description, inputSchema, outputSchema, … }, execute } を渡す形。
// 両方の置き場所を探し、両方の形を1つの辞書に入れて渡す（知らない項目は無視される）。
// 対応していないブラウザでは何もしない。
(() => {
  const script = document.currentScript;
  const endpoint = script.dataset.endpoint;
  const prefix = script.dataset.prefix; // 道具の名前の頭。ほかのサイトの道具と取り違えないように付ける
  const host = [window.toolManager, document.modelContext, navigator.modelContext].find((x) => x && typeof x.registerTool === 'function');
  const state = { status: host ? 'loading' : 'unsupported', tools: [], error: null };
  window.lodWebMCP = state; // 確かめるための印。登録できた道具の名前が入る
  if (!host || !endpoint) return;

  let seq = 0;
  async function rpc(method, params, signal) {
    const res = await fetch(endpoint, {
      method: 'POST',
      signal,
      headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' },
      body: JSON.stringify({ jsonrpc: '2.0', id: ++seq, method, params: params ?? {} }),
    });
    if (res.status === 429) throw new Error('回数が多すぎます。1分ほど待ってからお試しください。');
    if (!res.ok) throw new Error(`サーバが ${res.status} を返しました。`);
    const data = await res.json();
    if (data.error) throw new Error(data.error.message);
    return data.result;
  }

  async function call(name, args, signal) {
    const r = await rpc('tools/call', { name, arguments: args ?? {} }, signal);
    const text = (r.content ?? []).filter((c) => c.type === 'text').map((c) => c.text).join('\n');
    // 道具の誤りは、投げずに答えとして返す。文面は道具が書いたもので、AI が直して呼び直す手がかりになる。
    // 投げると、Chrome（159 で確かめた）は文面を捨てて「Tool execution failed.」だけを AI に渡す
    if (r.isError) return { isError: true, error: text || '道具が誤りを返しました。' };
    if (r.structuredContent) return r.structuredContent;
    try { return JSON.parse(text); } catch { return text; }
  }

  async function start() {
    const { tools } = await rpc('tools/list');
    const stop = new AbortController();
    try {
      for (const t of tools) {
        const about = {
          title: t.title ?? t.name,
          description: t.description,
          inputSchema: t.inputSchema ?? { type: 'object', properties: {} },
          outputSchema: t.outputSchema ?? { type: 'object' },
          // どれも読み取りだけ。答えには、ほかのサイトの文（記事のタイトルや引用）が入る
          annotations: { readOnlyHint: true, untrustedContentHint: true },
        };
        const name = `${prefix}_${t.name}`;
        await host.registerTool(
          { name, ...about, naturalLanguageProperties: about, execute: (input, options) => call(t.name, input, options?.signal) },
          { signal: stop.signal },
        );
        state.tools.push(name);
      }
      state.status = 'ready';
    } catch (e) {
      stop.abort(); // 途中で失敗したら、登録できた分も外す（半端な道具箱を見せない）
      state.tools = [];
      throw e;
    }
  }

  start().catch((e) => { state.status = 'failed'; state.error = String(e?.message ?? e); });
})();
