"""HTTP の口。/work-rules/sparql（SPARQL 1.1 Protocol）と /work-rules/mcp（MCP）。

MCP の作りは、別の MCP を Lambda で動かしたときに踏んだ障害への対処を引き継ぐ。
- 状態を持たず、SSE ではなく JSON で答える（Lambda は呼び出しをまたいで接続を保てない）
- /mcp の POST 以外は 405 で断る（GET は終わりのない SSE になり、時間切れまで課金される）
- subscriptions/listen を外す（同じ理由）
"""

import hmac
import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs

import anyio.to_thread
from mcp.extensions.skills.catalog import SkillCatalog
from mcp.extensions.skills.server import Skills
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse, PlainTextResponse, Response

from . import __version__, tools
from .engine import QueryError, engine

BASE = "/work-rules"
MAX_BODY = 60_000
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Accept, Content-Type, Mcp-Session-Id, Mcp-Protocol-Version, Mcp-Method, Mcp-Name",
    "Access-Control-Max-Age": "86400",
}
SERVICE_DESCRIPTION = """@prefix sd: <http://www.w3.org/ns/sparql-service-description#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
<https://lod-api.tanabata-inst.com/work-rules/sparql> a sd:Service ;
  sd:endpoint <https://lod-api.tanabata-inst.com/work-rules/sparql> ;
  sd:supportedLanguage sd:SPARQL11Query ;
  sd:resultFormat <http://www.w3.org/ns/formats/SPARQL_Results_JSON>, <http://www.w3.org/ns/formats/SPARQL_Results_XML>,
    <http://www.w3.org/ns/formats/SPARQL_Results_CSV>, <http://www.w3.org/ns/formats/Turtle> ;
  dcterms:license <https://creativecommons.org/licenses/by/4.0/> ;
  sd:defaultDataset [ a sd:Dataset ; sd:defaultGraph [ a sd:Graph ; dcterms:source <https://lod.tanabata-inst.com/work-rules/dataset> ] ] .
"""


def accept_list(value: str) -> list[str]:
    out = []
    for n, part in enumerate(value.split(",")):
        media, *params = [x.strip() for x in part.split(";")]
        weight = 1.0
        for p in params:
            if p.startswith("q="):
                try:
                    weight = float(p[2:])
                except ValueError:
                    weight = 0
        if media and weight > 0:
            out.append((-weight, n, media.lower()))
    return [m for _, _, m in sorted(out)]


async def sparql(request) -> Response:
    form = parse_qs(request.url.query, keep_blank_values=True)
    if request.method == "POST":
        body = await request.body()
        if len(body) > MAX_BODY:
            return PlainTextResponse("問い合わせが長すぎます。", 413)
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return PlainTextResponse("UTF-8 で送ってください。", 400)
        if kind == "application/sparql-query":
            form["query"] = [text]
        elif kind == "application/x-www-form-urlencoded":
            form |= parse_qs(text, keep_blank_values=True)
        else:
            return PlainTextResponse(
                "Content-Type は application/sparql-query か application/x-www-form-urlencoded にしてください。", 415
            )
    if "update" in form:
        return PlainTextResponse("読み取り専用です。更新はできません。", 403)
    if "default-graph-uri" in form or "named-graph-uri" in form:
        return PlainTextResponse("グラフの指定には対応していません。", 400)
    query = form.get("query", [])
    if not query and request.method == "GET":
        return Response(SERVICE_DESCRIPTION, media_type="text/turtle")
    if len(query) != 1:
        return PlainTextResponse("query を1つだけ指定してください。", 400)
    try:
        accept = accept_list(request.headers.get("accept", ""))
        media, body = await anyio.to_thread.run_sync(engine.run, query[0], accept)
    except QueryError as e:
        return PlainTextResponse(e.message, e.status)
    return Response(body, media_type=media + ("; charset=utf-8" if media.startswith("text/") else ""))


@lru_cache(1)
def skills() -> SkillCatalog:
    """使い方の手引き（skills/）。対応している相手（SEP-2640）は、MCP につなぐだけで受け取れる。"""
    return SkillCatalog(Path(__file__).parent / "skills")


def build_server() -> MCPServer:
    server = MCPServer(
        name="work-rules-lod",
        title="モデル就業規則 Linked Data",
        instructions=(
            "厚生労働省「モデル就業規則」7版（平成30年1月〜令和7年12月）の第4〜6章（労働時間・休日・休暇・賃金）を、"
            "原文・用語・版の変化・根拠の法令でたどる。まず search で言葉から探し、見つけた uri を "
            "dereference に渡して内容を読む。複雑な条件は run_sparql。版の違いは compare_editions、法令からは find_by_law、"
            "版と条番号が分かっているときは get_article が早い。"
            "答えるときは、どの版の話かを示し、原文から引用し、page のリンク（公表の PDF、e-Gov の条文）を添え、取り違えやすい語が"
            "あれば違いを説明すること。データに無いことを一般知識やほかの調べで補ったら、その部分を分けて書くこと。法改正の動きなど"
            "新しいことはこのデータに無い。聞かれたら Web などで確かめること。" + tools.NOTICE
        ),
        version=__version__,
        extensions=[Skills(skills())],
    )
    # 公開の口が無いので内部に触る。SDK が変わって無くなったら、黙って通さず KeyError で気づく
    del server._lowlevel_server._request_handlers["subscriptions/listen"]
    tools.register(server)
    server.custom_route(f"{BASE}/sparql", methods=["GET", "POST"])(sparql)

    @server.custom_route(f"{BASE}/health", methods=["GET"])
    async def health(_request):
        return JSONResponse({"status": "ok", "version": __version__})

    return server


class Gate:
    """いちばん外側。中継（edge/gateway.js）を通らない呼び出しを断り、CORS を付け、/mcp の GET を断る。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        secret = os.environ.get("ORIGIN_SECRET", "")
        given = dict(scope["headers"]).get(b"x-origin-secret", b"")
        if secret and not hmac.compare_digest(secret.encode(), given):
            return await PlainTextResponse("Forbidden", 403)(scope, receive, send)
        if scope["method"] == "OPTIONS":
            return await Response(status_code=204, headers=CORS)(scope, receive, send)
        if scope["path"].rstrip("/") == f"{BASE}/mcp" and scope["method"] != "POST":
            return await Response(status_code=405, headers={"Allow": "POST, OPTIONS", **CORS})(scope, receive, send)

        async def send_cors(message):
            if message["type"] == "http.response.start":
                skip = {k.lower().encode() for k in CORS}
                kept = [h for h in message["headers"] if h[0].lower() not in skip]
                message = {**message, "headers": kept + [(k.lower().encode(), v.encode()) for k, v in CORS.items()]}
            await send(message)

        await self.app(scope, receive, send_cors)


def create_app():
    return Gate(
        build_server().streamable_http_app(
            streamable_http_path=f"{BASE}/mcp",
            json_response=True,
            stateless_http=True,
            # localhost で待つ開発用サーバを守る機能。公開の口には当たらない
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=False, allowed_hosts=[], allowed_origins=[]
            ),
        )
    )
