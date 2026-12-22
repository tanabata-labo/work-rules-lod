const $ = (id) => document.getElementById(id);
const samples = JSON.parse($('samples').textContent);
const BASE = 'https://lod.tanabata-inst.com/';
const ENDPOINT = (location.hostname === '127.0.0.1' ? '' : 'https://lod-api.tanabata-inst.com') + '/work-rules/sparql';
for (const [i, s] of samples.entries()) $('sample').append(new Option(s.title, i));
const show = () => { $('query').value = samples[$('sample').value].query; };
$('sample').addEventListener('change', show);
show();

function cell(v) {
  const td = document.createElement('td');
  if (!v) return td;
  if (v.type === 'uri' && /^https?:/.test(v.value)) {
    const a = document.createElement('a');
    a.href = v.value;
    a.textContent = v.value.replace(BASE, '');
    td.append(a);
  } else td.textContent = v.value;
  return td;
}
async function run() {
  $('run').disabled = true;
  $('status').textContent = '実行しています…';
  $('result').replaceChildren();
  try {
    const res = await fetch(ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/sparql-query', Accept: 'application/sparql-results+json, text/turtle;q=0.9' },
      body: $('query').value,
    });
    const text = await res.text();
    if (!res.ok) { $('status').textContent = text; return; }
    if (!(res.headers.get('content-type') || '').includes('sparql-results')) {
      const pre = document.createElement('pre'); pre.textContent = text; $('result').append(pre); $('status').textContent = '結果'; return;
    }
    const data = JSON.parse(text);
    if ('boolean' in data) { $('status').textContent = data.boolean ? 'はい（true）' : 'いいえ（false）'; return; }
    const vars = data.head.vars, rows = data.results.bindings;
    $('status').textContent = rows.length + ' 件' + (rows.length > 500 ? '（はじめの500件を表示）' : '');
    const table = document.createElement('table'), head = table.createTHead().insertRow(), body = table.createTBody();
    for (const v of vars) { const th = document.createElement('th'); th.scope = 'col'; th.textContent = v; head.append(th); }
    for (const r of rows.slice(0, 500)) body.insertRow().append(...vars.map((v) => cell(r[v])));
    $('result').append(table);
  } catch { $('status').textContent = '通信できませんでした。しばらくしてからお試しください。'; } finally { $('run').disabled = false; }
}
$('run').addEventListener('click', run);
