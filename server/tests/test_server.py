import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from work_rules_lod import engine as eng
from work_rules_lod import tools
from work_rules_lod.engine import QueryError, engine
from work_rules_lod.guard import uses_service
from work_rules_lod.handler import lambda_handler

ROOT = Path(__file__).resolve().parents[2]
HOLDOUT_TOP5 = 0.75
HEAVY = "SELECT (COUNT(*) AS ?n) {?a ?b ?c . ?d ?e ?f . ?g ?h ?i}"


def call(method, path, *, query="", body=None, **headers):
    h = {k.replace("_", "-"): v for k, v in headers.items()}
    event = {
        "version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": query, "headers": h,
        "requestContext": {"http": {"method": method, "path": path, "sourceIp": "192.0.2.1"}, "stage": "$default"},
        "isBase64Encoded": False,
    }  # fmt: skip
    if body is not None:
        event["body"] = body
    return lambda_handler(event, None)


def text(res):
    import base64

    return base64.b64decode(res["body"]).decode() if res.get("isBase64Encoded") else res["body"]


def mcp(method, params=None):
    res = call(
        "POST", "/work-rules/mcp",
        body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}),
        content_type="application/json", accept="application/json, text/event-stream",
    )  # fmt: skip
    assert res["statusCode"] == 200, res
    return json.loads(text(res))


def tool(name, **args):
    r = mcp("tools/call", {"name": name, "arguments": args})["result"]
    return r["isError"], r["content"][0]["text"]


# ---- 守り ----
@pytest.mark.parametrize(
    "q",
    [
        "SELECT * {SERVICE <http://x/> {?s ?p ?o}}",
        "SELECT * {service silent<http://x/>{?s ?p ?o}}",
        "SELECT * {?s ?p ?o}#\nSERVICE",
        "SELECT * {FILTER(1<2)SERVICE<http://x/>{?s ?p ?o}}",
        "PREFIX a: <http://x/#> SELECT * {a:b\\# ?p ?o . SERVICE <http://x/> {?s ?p ?o}}",
        "SELECT * {?s ?p '''a'b''' . SERVICE ?x {?s ?p ?o}}",
        'SELECT * {?s ?p "a\\"" . SERVICE ?x {?s ?p ?o}}',
        "SELECT * {?s ?p 'a'. # it's\r SERVICE ?x {?s ?p ?o}}",
    ],
)
def test_service_is_found(q):
    assert uses_service(q)


@pytest.mark.parametrize(
    "q", ["SELECT ?service {?service ?p 'SERVICE'}", "SELECT * {?s <http://x/service> ex:service} # SERVICE", "ASK {ex:service-a ?p ?o}"]
)
def test_service_is_not_found(q):
    assert not uses_service(q)


def test_worker_cannot_open_sockets():
    """SERVICE の検査をすり抜けても、子プロセスから通信できない（Linux だけ）。"""
    if sys.platform != "linux":
        pytest.skip("Lambda と同じ Linux で確かめる")
    import http.server
    import threading

    hit = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hit.append(1)

        do_POST = do_GET

    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    engine.run("ASK {?s ?p ?o}")
    req = {"query": f"SELECT * {{SERVICE <http://127.0.0.1:{s.server_port}/> {{?s ?p ?o}}}}", "accept": []}
    engine._proc.stdin.write(json.dumps(req).encode() + b"\n")
    engine._proc.stdin.flush()
    res = engine._next(10)
    s.shutdown()
    assert res["status"] == 400 and not hit


def test_heavy_query_is_stopped_and_engine_recovers(monkeypatch):
    monkeypatch.setattr(eng, "TIMEOUT", 1.0)
    t = time.perf_counter()
    with pytest.raises(QueryError) as e:
        engine.run(HEAVY)
    assert e.value.status == 503 and time.perf_counter() - t < 5
    assert json.loads(engine.run("ASK {?s ?p ?o}")[1])["boolean"] is True


def test_worker_has_no_secrets(monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    seen = {}
    real = eng.subprocess.Popen
    monkeypatch.setattr(eng.subprocess, "Popen", lambda *a, **k: seen.update(k["env"]) or real(*a, **k))
    engine.close()
    engine.run("ASK {?s ?p ?o}")
    assert "AWS_SECRET_ACCESS_KEY" not in seen


def test_origin_secret(monkeypatch):
    monkeypatch.setenv("ORIGIN_SECRET", "s3cret")
    assert call("GET", "/work-rules/health")["statusCode"] == 403
    assert call("GET", "/work-rules/health", x_origin_secret="s3cret")["statusCode"] == 200


# ---- SPARQL ----
def test_all_questions_answer():
    for f in sorted((ROOT / "queries").glob("*.rq")):
        res = call("GET", "/work-rules/sparql", query="query=" + quote(f.read_text(encoding="utf-8")))
        assert res["statusCode"] == 200 and json.loads(text(res))["results"]["bindings"], f.name


@pytest.mark.parametrize("kind", ["application/sparql-query", "application/x-www-form-urlencoded"])
def test_post(kind):
    q = "SELECT (COUNT(*) AS ?n) {?s ?p ?o}"
    res = call("POST", "/work-rules/sparql", body=q if "sparql" in kind else "query=" + quote(q), content_type=kind, accept="text/csv")
    assert res["statusCode"] == 200 and text(res).split() == ["n", str(int(text(res).split()[1]))]
    assert res["headers"]["access-control-allow-origin"] == "*" and res["headers"]["content-type"].startswith("text/csv")


def test_errors():
    sp = "/work-rules/sparql"
    assert call("GET", sp, query="query=SELEC")["statusCode"] == 400
    assert call("GET", sp, query="query=" + quote("SELECT * {SERVICE <http://x/> {?s ?p ?o}}"))["statusCode"] == 400
    assert call("POST", sp, body="update=x", content_type="application/x-www-form-urlencoded")["statusCode"] == 403
    assert call("POST", sp, body="DELETE WHERE {?s ?p ?o}", content_type="application/sparql-query")["statusCode"] == 400
    assert call("GET", sp, query="query=" + "a" * 10_001)["statusCode"] == 413
    assert call("GET", sp)["headers"]["content-type"].startswith("text/turtle")
    assert call("OPTIONS", sp)["statusCode"] == 204


# ---- MCP ----
def test_mcp_basics():
    init = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}
    r = mcp("initialize", init)
    assert r["result"]["serverInfo"]["name"] == "work-rules-lod"
    names = {t["name"] for t in mcp("tools/list")["result"]["tools"]}
    assert names == {f.__name__ for f in tools.ALL}
    assert call("GET", "/work-rules/mcp")["statusCode"] == 405


def test_skills_are_served():
    """SEP-2640。新しい版の MCP（2026-07-28）で、名乗り・一覧・中身が取れること。"""
    meta = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {"extensions": {"io.modelcontextprotocol/skills": {}}},
    }

    def new(method, name=None, **params):
        extra = {"mcp_name": name} if name else {}
        res = call(
            "POST", "/work-rules/mcp",
            body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": {**params, "_meta": meta}}),
            content_type="application/json", accept="application/json, text/event-stream",
            mcp_protocol_version="2026-07-28", mcp_method=method, **extra,
        )  # fmt: skip
        assert res["statusCode"] == 200, text(res)
        return json.loads(text(res))["result"]

    found = new("server/discover")
    assert "2026-07-28" in found["supportedVersions"] and "io.modelcontextprotocol/skills" in found["capabilities"]["extensions"]
    skills = new("skills/list")["skills"]
    assert {s["frontmatter"]["name"] for s in skills} == {"model-work-rules-lookup", "compare-own-work-rules"}
    names = {f.__name__ for f in tools.ALL}
    for s in skills:
        assert len(s["frontmatter"]["description"]) <= 1024
        body = new("resources/read", name=s["uri"], uri=s["uri"])["contents"][0]["text"]
        assert new("skills/get", name=s["uri"], uri=s["uri"])["skill"]["uri"] == s["uri"]
        # 手引きに書いた道具と項目が、本当にあること
        used = set(re.findall(r"`([a-z_]+)`", body))
        fields = {"weak", "text", "text_changes", "changes", "page", "laws", "established_by", "everyday_sense", "easily_confused_with"}
        fields |= {"commentary", "option_caption", "laws_cited_in_rule", "laws_cited_in_commentary", "notes_on_source_errors"}
        assert used <= names | fields | {"number_in_each_edition"}, used - names - fields


def test_mcp_error_is_readable():
    err, msg = tool("dereference", uri="term/none")
    assert err and "search で探してください" in msg
    err, msg = tool("run_sparql", query="SELECT * {SERVICE <http://x/> {?s ?p ?o}}")
    assert err and "SERVICE" in msg


def first(query, **kw):
    return tools.search(query, **kw)["results"][0]


def test_search():
    err, t = tool("search", query="有休")
    assert not err and "年次有給休暇" in t and "専門家の確認" in t
    assert {first(q)["name"] for q in ("有休", "ﾕｳｷｭｳｷｭｳｶ", "年次有給休暇", "有休は何日もらえる")} == {"年次有給休暇"}
    assert first("36協定")["name"] == first("３６協定")["name"] == "三六協定"
    assert first("忌引き")["matched"] == "検索用の言い換え"
    assert first("労働基準法第37条", kind="law")["name"] == "労働基準法第37条"
    assert {r["kind"] for r in tools.search("年次有給休暇", kind="article")["results"]} == {"条"}
    assert "言い換えて" in tools.search("量子コンピュータ")["message"]
    for bad in ({"query": " "}, {"query": "a" * 201}, {"query": "有休", "kind": "x"}):
        with pytest.raises(ValueError):
            tools.search(**bad)


def test_only_missed_words_are_logged(caplog):
    from search_misses import collect

    caplog.set_level("INFO", logger="work_rules_lod")
    tools.search("有休")
    assert not caplog.messages
    tools.search("量子コンピュータ")
    tools.search("量子コンピュータ")
    tools.search("ghijk@example.com 090-1234-5678")
    rows = collect(["[INFO]\t2027-01-01T00:00:00Z\tid\t" + m for m in caplog.messages] + ["START RequestId: x"])
    assert rows[0][:2] == (2, "量子コンピュータ")
    assert [r[1] for r in rows[1:]] == ["＊ ＊"]


def test_search_quality():
    """用語名・別の表記は必ず3位以内。日常の言い方は、独立に作った問いで割合を見る。"""
    from eval_search import holdout, rank
    from search_cases import EXACT, OTHER

    assert all(0 < rank(q, w) <= 3 for q, w in EXACT + OTHER)
    hit = [any(0 < rank(q, w) <= 5 for w in ws) for q, ws in holdout()]
    assert sum(hit) / len(hit) >= HOLDOUT_TOP5


def test_dereference():
    t = tools.dereference("https://lod.tanabata-inst.com/work-rules/term/c040")
    assert t["term"] == "代休" and "振替休日" in t["easily_confused_with"]
    t = tools.dereference("term/c067")
    assert t["old_names"][0]["replaced_in"] == "令和7年12月版" and t["ground"] == ["法律の義務"]
    assert tools.dereference("wr:establishes")["kind"] == ["http://www.w3.org/2002/07/owl#ObjectProperty"]
    assert tools.dereference("term/c040.ttl")["term"] == "代休"
    for bad in ("https://example.com/x", "term/c999", "term/c040> ?p ?o } #"):
        with pytest.raises(ValueError):
            tools.dereference(bad)


def test_every_uri_can_be_dereferenced():
    rows = engine.rows("SELECT DISTINCT ?s {?s ?p ?o FILTER(isIRI(?s) && STRSTARTS(STR(?s), 'https://lod.tanabata-inst.com/work-rules/'))}")
    assert len(rows) > 1300
    for r in rows:
        d = tools.dereference(r["s"])
        assert d["uri"] == r["s"] and d["kind"] and len(json.dumps(d, ensure_ascii=False)) < 60_000, r["s"]


def test_source_text_and_links():
    """原文と、人が読むページへのリンクが、どの道具からも返ること。"""
    r = tools.get_article(number=22)
    assert [a["option"] for a in r["articles"]] == ["例1", "例2"]
    assert "労働したものとみなす" in r["articles"][0]["text"] and "まで繰り下げる" in r["articles"][1]["text"]
    assert all(re.search(r"\.pdf#page=\d+$", a["page"]) for a in r["articles"]) and "努力義務" in r["commentary"][0]["text"]
    assert "commentary" not in tools.get_article(number=22, include_commentary=False)
    law = tools.dereference("term/c050")["laws"][0]
    assert law["page"].startswith("https://laws.e-gov.go.jp/law/322AC0000000049/") and "#Mp-Ch_4-At_39" in law["page"]
    assert all("#" in x["law_page"] for x in tools.find_by_law("労基法", "37")["cited_by"])
    c = tools.compare_editions("r05-07")
    assert any("立候補" in p or "候補者" in p for x in c["text_changes"] for y in x["passages"] for p in y["new"])
    assert len(json.dumps(tools.compare_editions("h30-01", include_commentary=True), ensure_ascii=False)) < 100_000
    hit = tools.search("下の表のとおり勤続期間に応じた日数")["results"]
    assert any(x["matched"] == "規程例の原文" and "勤続期間に応じた日数" in x["passage"] for x in hit)


def test_every_article_has_text_and_page():
    n = "SELECT (COUNT(DISTINCT ?x) AS ?n) { ?x a ?t . VALUES ?t { wr:Article wr:Commentary wr:ChapterIntro } "
    total = tools.q(n + "}")[0]["n"]
    assert total == tools.q(n + "?x wr:sourceText ?s ; foaf:page ?p }")[0]["n"] == "463"
    assert not tools.q("SELECT ?x { ?x a wr:LawProvision FILTER NOT EXISTS { ?x foaf:page ?p } }")


def test_helpers_give_approved_answers():
    a = tools.get_article(title="年次有給休暇", edition_id="令和3年4月")["articles"][0]
    assert a["number"] == "22" and "第26条" in " ".join(a["notes_on_source_errors"])
    c = tools.compare_editions("r04-11", "r05-07")
    assert "changes" not in c and c["message"]
    c = tools.compare_editions("令和5年7月版")
    assert any(x["article"] == "32" and x.get("paragraph") == "2" for x in c["changes"])
    assert {r["number"] for r in tools.find_by_law("労基法", "37")["cited_by"]} == {"40", "42"}
    for e in tools.editions():
        assert tools.get_article(number=20, edition_id=e["id"])["articles"]
