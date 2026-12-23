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
var FILE = /\.(html|ttl|trig|jsonld|css|js|rq|md|txt)$/;
// データごとの置き場。/work-rules/…、/extinct-media/…
var DATASET = /^\/(work-rules|extinct-media)(\/|$)/;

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
    var m = DATASET.exec(uri);
    if (uri === '/' || (m && uri === '/' + m[1] + '/')) { r.uri = uri + 'index.html'; return r; }
    if (m && uri === '/' + m[1]) { return redirect(301, 'Moved Permanently', uri + '/'); }
    if (m && !FILE.test(uri) && uri.slice(-1) !== '/') {
        return redirect(303, 'See Other', uri + extension(accept));
    }
    return r;
}
