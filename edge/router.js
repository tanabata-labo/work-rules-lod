// CloudFront Function（viewer-request）。URI を文書へ 303 で送る。
//   https://lod.tanabata-inst.com/work-rules/term/c050
//     → ブラウザ: term/c050.html ／ Turtle: term/c050.ttl ／ JSON-LD: term/c050.jsonld
var FORMATS = {
    'text/html': '.html',
    'application/xhtml+xml': '.html',
    'text/turtle': '.ttl',
    'application/ld+json': '.jsonld',
    'application/json': '.jsonld'
};
var FILE = /\.(html|ttl|jsonld|css|js|rq|md|txt)$/;

function extension(accept) {
    var best = '.html', top = 0;
    var parts = accept.split(',');
    for (var i = 0; i < parts.length; i++) {
        var f = parts[i].split(';');
        var ext = FORMATS[f[0].trim().toLowerCase()];
        var q = 1;
        for (var j = 1; j < f.length; j++) {
            var p = f[j].trim();
            if (p.indexOf('q=') === 0) { q = parseFloat(p.slice(2)) || 0; }
        }
        if (ext && q > top) { top = q; best = ext; }
    }
    return best;
}

function redirect(status, text, to) {
    return {
        statusCode: status,
        statusDescription: text,
        headers: {
            'location': { value: to },
            'vary': { value: 'Accept' },
            'access-control-allow-origin': { value: '*' },
            'cache-control': { value: 'no-store' }
        }
    };
}

function handler(event) {
    var r = event.request, uri = r.uri;
    var accept = r.headers.accept ? r.headers.accept.value : '';
    if (uri === '/' || uri === '/work-rules/') { r.uri = uri + 'index.html'; return r; }
    if (uri === '/work-rules') { return redirect(301, 'Moved Permanently', '/work-rules/'); }
    if (uri === '/work-rules/mcp' || uri === '/work-rules/health') { return r; }
    if (uri === '/work-rules/sparql') {
        // ブラウザで開いたときだけ入力画面へ。問い合わせはそのまま通す
        if (r.method === 'GET' && !r.querystring.query && accept.indexOf('text/html') !== -1) {
            return redirect(303, 'See Other', '/work-rules/sparql.html');
        }
        return r;
    }
    if (uri.indexOf('/work-rules/') === 0 && !FILE.test(uri) && uri.slice(-1) !== '/') {
        return redirect(303, 'See Other', uri + extension(accept));
    }
    return r;
}
