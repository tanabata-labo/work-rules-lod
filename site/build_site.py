"""データから、URI ごとの文書（HTML・Turtle・JSON-LD）を site/dist/ に作る。
使い方: uv run --no-project --with rdflib --with markdown python site/build_site.py"""

import html
import json
import re
import shutil
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import markdown
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCAT, DCTERMS, FOAF, ORG, OWL, RDF, RDFS, SKOS, VOID, XSD

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "site/dist"
HOST = "https://lod.tanabata-inst.com"
B = HOST + "/work-rules/"
API = "https://lod-api.tanabata-inst.com/work-rules/"
WR, LRM, XL = Namespace(B + "def#"), Namespace("http://iflastandards.info/ns/lrm/lrmer/"), Namespace("http://www.w3.org/2008/05/skos-xl#")
NDL = Namespace("http://ndl.go.jp/dcndl/terms/")
REPO = "https://github.com/tanabata-labo/work-rules-lod"
DUMPS = ("data.ttl", "text.ttl", "vocabulary.ttl", "ontology.ttl", "shapes.ttl")

# WebMCP は Chrome の試験運用（origin trial）中。登録して得たトークンを site/origin-trial.txt に置くと、全ページに入る
_trial = ROOT / "site/origin-trial.txt"
TRIAL = f'<meta http-equiv="origin-trial" content="{html.escape(_trial.read_text(encoding="utf-8").strip())}">' if _trial.exists() else ""
WEBMCP = TRIAL + f'<script src="/work-rules/webmcp.js" data-endpoint="{API}mcp" data-prefix="work_rules" defer></script>'

pool, pending = ThreadPoolExecutor(16), []

g = Graph()
for n in DUMPS[:4]:
    g.parse(ROOT / n)
v = lambda s, p: g.value(s, p)
esc = lambda s: html.escape(str(s))
local = lambda u: str(u)[len(B) :]
LATEST = URIRef(B + "version/r07-12")

NAMES = {
    SKOS.definition: "定義", SKOS.scopeNote: "使い方の注", SKOS.historyNote: "版による変化", SKOS.note: "注", SKOS.altLabel: "別の表記", SKOS.hiddenLabel: "検索用の表記",
    SKOS.broader: "上位の語", SKOS.narrower: "下位の語", SKOS.related: "関連する語", SKOS.member: "含まれる語", SKOS.hasTopConcept: "いちばん上の語", SKOS.prefLabel: "名前",
    SKOS.exactMatch: "同じ件名（国立国会図書館）", SKOS.closeMatch: "近い件名（国立国会図書館）", SKOS.broadMatch: "より広い件名（国立国会図書館）", SKOS.relatedMatch: "関連する件名（国立国会図書館）",
    DCTERMS.title: "題名", DCTERMS.alternative: "目次での見出し", DCTERMS.creator: "作成者", DCTERMS.publisher: "公表した者", DCTERMS.issued: "公表・公開", DCTERMS.identifier: "識別子", DCTERMS.language: "言語",
    DCTERMS.isPartOf: "全体", DCTERMS.hasPart: "含まれるもの", DCTERMS.isVersionOf: "版をまたぐまとまり", DCTERMS.hasVersion: "版", DCTERMS.replaces: "前のもの", DCTERMS.subject: "扱っている用語・主題",
    DCTERMS.source: "もとの資料", DCTERMS.references: "参照", DCTERMS.license: "ライセンス", DCTERMS.rights: "出典と加工の表示", DCTERMS.description: "説明", DCTERMS["format"]: "ファイル形式",
    LRM.R2: "各版での現れ", LRM.R3: "ファイル", LRM.R20: "補う相手", XL.literalForm: "表記", NDL.transcription: "よみ", FOAF.name: "名前", FOAF.page: "読むページ", FOAF.homepage: "入口", RDFS.label: "名前", RDFS.comment: "説明",
    DCTERMS.modified: "直した日", DCTERMS.contributor: "加工した者", ORG.subOrganizationOf: "上位の組織", OWL.sameAs: "同じもの（ほかのデータ）", DCAT.distribution: "ファイル", DCAT.downloadURL: "ダウンロード", DCAT.mediaType: "形式",
    VOID.dataDump: "まとめて取るファイル", VOID.sparqlEndpoint: "SPARQL エンドポイント", VOID.subset: "部分", VOID.triples: "トリプルの数", VOID.vocabulary: "使っている語彙", VOID.exampleResource: "例", VOID.uriSpace: "URI の始まり",
    VOID.linkPredicate: "つなぎ方", VOID.subjectsTarget: "つなぐ元", VOID.objectsTarget: "つなぐ先",
}  # fmt: skip
for s, o in g.subject_objects(RDFS.label):
    if o.language == "en":
        continue
    NAMES.setdefault(s, str(o))
INVERSE = [
    (WR.establishes, "この用語を定めている条"), (WR.cites, "引用している条・解説"), (WR.definedByLaw, "この条文が定義している用語"), (WR.legalBasis, "この条文を根拠とする用語"),
    (WR.excludableFromPremiumBase, "この条文により、割増賃金の基礎から除ける手当"), (WR.explains, "この条の解説"), (WR.change, "変わった条"), (WR.ground, "この根拠による休み"),
    (WR.changeType, "この種類の変化"), (DCTERMS.subject, "触れている条・解説（現行の版）"), (LRM.R3, "このファイルに収まる版"), (SKOS.member, "分類の見出し"), (DCTERMS.replaces, "次のもの"),
    (XL.prefLabel, "この表記の用語"), (XL.altLabel, "この表記の用語"), (XL.hiddenLabel, "この表記の用語"), (LRM.R20, "補っている解説"), (DCTERMS.isPartOf, "含まれるもの"),
]  # fmt: skip
HIDE = {RDF.type, SKOS.inScheme, SKOS.topConceptOf, SKOS.definition, SKOS.note, XL.prefLabel, XL.altLabel, XL.hiddenLabel, WR.everydaySense, SKOS.hasTopConcept, RDFS.isDefinedBy, DCTERMS.hasVersion, WR.sourceText, WR.optionCaption, FOAF.page}
ORDER = [SKOS.scopeNote, SKOS.historyNote, WR.easilyConfusedWith, SKOS.broader, SKOS.narrower, SKOS.related, WR.ground, WR.articleNumber, WR.establishes, WR.cites, WR.definedByLaw, WR.legalBasis]
KINDS = {WR.RegulationWork: "規程（著作）", WR.CommentaryWork: "解説（著作）", WR.Edition: "版", WR.EditionFile: "ファイル", WR.ArticleSeries: "条（版をまたぐまとまり）", WR.Article: "規程例の条", WR.CommentarySeries: "解説（版をまたぐまとまり）",
    WR.Commentary: "解説", WR.ChapterIntro: "章の前書き", WR.Change: "版の間の変化", WR.LawProvision: "法令の条文", SKOS.Concept: "用語", SKOS.Collection: "分類の見出し", SKOS.ConceptScheme: "用語集・値の一覧", XL.Label: "用語の表記", FOAF.Organization: "組織", DCAT.Distribution: "ファイル", VOID.Linkset: "ほかのデータへのつながり", VOID.Dataset: "データ"}  # fmt: skip


def label(u) -> str:
    if isinstance(u, Literal):
        return str(u)
    types = set(g.objects(u, RDF.type))
    if WR.Article in types or WR.Commentary in types:
        arts = [u] if WR.Article in types else sorted(g.objects(u, WR.explains), key=sort_key)
        ed = v(v(u, DCTERMS.isPartOf), WR.editionStatement)
        no = "・".join(dict.fromkeys(f"第{v(a, WR.articleNumber)}条" for a in arts))
        opt = "・".join(str(x) for a in arts if (x := v(v(a, DCTERMS.isVersionOf), WR.optionLabel)))
        return f"{ed} {no} {v(u, DCTERMS.title)}" + (f"（{opt}）" if opt else "") + ("の解説" if WR.Commentary in types else "")
    if WR.ChapterIntro in types:
        ed = v(v(u, DCTERMS.isPartOf), WR.editionStatement)
        return f"{ed} 第{v(u, WR.chapterNumber)}章 {v(u, DCTERMS.title)}（前書き）"
    if WR.Edition in types:
        return f"{v(u, WR.editionStatement)}" + ("（解説）" if str(u).endswith("-note") else "")
    if WR.ArticleSeries in types:
        return f"{v(u, DCTERMS.title)}" + (f"（{o}）" if (o := v(u, WR.optionLabel)) else "")
    if WR.CommentarySeries in types:
        return "、".join(label(x) for x in sorted(g.objects(u, LRM.R20), key=sort_key)) + "の解説"
    if WR.Change in types:
        return f"{label(v(None, WR.change) or next(g.subjects(WR.change, u)))}の変化"
    if WR.EditionFile in types:
        return local(u).split("/")[1]
    for p in (SKOS.prefLabel, DCTERMS.title, XL.literalForm, FOAF.name, RDFS.label):
        if x := next((o for o in g.objects(u, p) if o.language != "en"), None):
            return str(x)
    s = str(u)
    if "id.ndl.go.jp/auth/ndlsh/" in s:
        return "件名標目 " + s.rsplit("/", 1)[1]
    return s


def sort_key(x):
    if isinstance(x, Literal):
        return (0, "", 0, str(x))
    ed = v(x, DCTERMS.isPartOf)
    when = str(v(ed, DCTERMS.issued) or "") if ed else str(v(x, DCTERMS.issued) or "")
    return (1, when, int(v(x, WR.articleNumber) or 0), str(x))


subjects = sorted({s for s in g.subjects() if isinstance(s, URIRef) and str(s).startswith(B) and "#" not in str(s)}, key=str)
known = set(subjects)


def link(o, here) -> str:
    if isinstance(o, Literal):
        t = {"true": "はい", "false": "いいえ"}.get(str(o), str(o)) if o.datatype == XSD.boolean else str(o)
        return esc(t)
    if not re.match(r"https?:", str(o)):
        return esc(o)
    # サイトの中は絶対パスにする（手元でも本番でも同じに動く）
    href = str(o)[len(HOST) :] if str(o).startswith(HOST) else str(o)
    return f'<a href="{esc(href)}">{esc(label(o))}</a>'


def items(xs, here) -> str:
    xs = [link(x, here) for x in xs]
    return xs[0] if len(xs) == 1 else "<ul>" + "".join(f"<li>{x}</li>" for x in xs) + "</ul>"


def page(title, body, path, kind="", alt=True) -> str:
    links = ""
    foot = ""
    if alt:
        stem = path.rsplit("/", 1)[-1]
        links = f'<link rel="alternate" type="text/turtle" href="{esc(stem)}.ttl"><link rel="alternate" type="application/ld+json" href="{esc(stem)}.jsonld">'
        foot = f'<p>このページのデータ: <a href="{esc(stem)}.ttl">Turtle</a>・<a href="{esc(stem)}.jsonld">JSON-LD</a></p>'
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} — モデル就業規則 Linked Data</title><link rel="icon" href="data:,"><link rel="stylesheet" href="/work-rules/style.css">{WEBMCP}{links}</head><body>
<header class="top"><div class="wrap"><nav aria-label="サイト内"><a href="/work-rules/">モデル就業規則 Linked Data</a><a href="/work-rules/sparql.html">SPARQL を試す</a><a href="/work-rules/source-discrepancies.html">原本で見つかった誤り</a><a href="{REPO}">GitHub</a></nav></div></header>
<main class="wrap">{f'<p class="kind">{esc(kind)}</p>' if kind else ''}<h1>{esc(title)}</h1>
{body}
</main><footer><div class="wrap">{foot}<p>出典：厚生労働省ホームページ「モデル就業規則」。株式会社七夕研究所が加工して作成したもので、<strong>厚生労働省が作成したものではありません。</strong>用語の定義や分類は、労務の専門家の確認を受けていません。法的な判断には、原本と法令を確かめてください。</p><p>原文は<a href="https://www.digital.go.jp/resources/open_data/public_data_license_v1.0">公共データ利用規約 第1.0版</a>、そのほかのデータは <a href="https://creativecommons.org/licenses/by/4.0/deed.ja">CC BY 4.0</a> 株式会社七夕研究所</p></div></footer>
</body></html>
"""


def text_html(text: str) -> str:
    """原文。表の行（| で始まる）は表に、ほかは1行を1段落にする。"""
    out, table = [], []

    def flush():
        if table:
            row = lambda s: "<tr>" + "".join(f"<td>{esc(c.strip())}</td>" for c in s[1:-1].split("|")) + "</tr>"
            out.append('<div class="scroll"><table>' + "".join(row(s) for i, s in enumerate(table) if i != 1) + "</table></div>")
            table.clear()

    for s in text.split("\n"):
        if s.startswith("|"):
            table.append(s)
            continue
        flush()
        if s:
            out.append(f"<p>{esc(s)}</p>")
    flush()
    return "".join(out)


def source_text(u, title: str) -> str:
    cap = v(u, WR.optionCaption)
    pdf = v(u, FOAF.page)
    return (
        f'<section class="source"><h2>{esc(title)}</h2>'
        + (f'<div class="caption">{text_html(cap)}</div>' if cap else "")
        + f'<blockquote cite="{esc(pdf)}">{text_html(v(u, WR.sourceText))}</blockquote>'
        + f'<p class="sub">出典：厚生労働省ホームページ「モデル就業規則」（<a href="{esc(pdf)}">公表の PDF のこのページ</a>、<a href="https://www.digital.go.jp/resources/open_data/public_data_license_v1.0">公共データ利用規約 第1.0版</a>）。'
        "文字は、誤りも含めて直していません。＿ は空欄、〔 〕は式や図を七夕研究所が文字に書き起こしたものです。</p></section>"
    )


def props(pairs) -> str:
    return '<dl class="props">' + "".join(f"<dt>{esc(a)}</dt><dd>{b}</dd>" for a, b in pairs) + "</dl>" if pairs else ""


def resource(u) -> str:
    types = set(g.objects(u, RDF.type))
    kind = next((KINDS[t] for t in KINDS if t in types), "データ")
    if (u, SKOS.inScheme, URIRef(B + "vocabulary")) not in g and SKOS.Concept in types:
        kind = "値"
    body = ""
    if d := v(u, SKOS.definition):
        body += f'<p class="lead">{esc(d)}</p>'
    if e := v(u, WR.everydaySense):
        body += f'<p class="warn"><strong>日常語では違う意味で使われます。</strong> {esc(e)}</p>'
    notes = sorted(g.objects(u, SKOS.note)) + [n for c in g.subjects(WR.explains, u) for n in g.objects(c, SKOS.note)]
    head = "原本の番号のずれ" if types & {WR.Article, WR.Commentary} else "注"
    body += "".join(f'<p class="warn"><strong>{head}:</strong> {esc(n)}</p>' for n in notes)
    if WR.LawProvision in types:
        body += f'<p class="lead"><a href="{esc(v(u, FOAF.page))}">e-Gov 法令検索で、この時点の条文を読む</a></p>'
    if v(u, WR.sourceText):
        body += source_text(u, "原文")
    for c in sorted(g.subjects(WR.explains, u)):
        body += source_text(c, "解説の原文")
    out = defaultdict(list)
    for p, o in g.predicate_objects(u):
        if p not in HIDE:
            out[p].append(o)
    out[SKOS.related] = [o for o in out[SKOS.related] if o not in out.get(WR.easilyConfusedWith, [])]
    out[DCTERMS.subject] = [o for o in out[DCTERMS.subject] if o not in out.get(WR.establishes, [])]
    out[WR.legalBasis] = [o for o in out[WR.legalBasis] if o not in out.get(WR.definedByLaw, [])]
    out[SKOS.broader] = [o for o in out[SKOS.broader] if o not in out.get(WR.broaderPartitive, [])]
    keys = [p for p in ORDER if out.get(p)] + sorted((p for p in out if p not in ORDER and out[p]), key=lambda p: NAMES.get(p, str(p)))
    pairs = [(NAMES.get(p, local(p) if str(p).startswith(B) else str(p)), items(sorted(out[p], key=sort_key), u)) for p in keys]
    if x := v(u, XL.prefLabel):
        pairs.insert(0, ("よみ", esc(v(x, NDL.transcription))))
    body += props(pairs)
    inv = []
    for p, name in INVERSE:
        xs = sorted(set(g.subjects(p, u)), key=sort_key)
        if p == DCTERMS.subject:
            xs = [x for x in xs if str(v(x, DCTERMS.isPartOf) or "").removesuffix("-note") == str(LATEST) and (x, WR.establishes, u) not in g]
        if p == DCTERMS.isPartOf and (u, DCTERMS.hasPart, None) in g:
            continue
        if xs:
            inv.append((name, items(xs, u)))
    if inv:
        body += "<h2>つながっているもの</h2>" + props(inv)
    body += f'<p class="sub">URI: <code>{esc(u)}</code></p>'
    return page(label(u), body, local(u), kind)


def one(u) -> Graph:
    x = Graph()
    for p, n in g.namespaces():
        x.bind(p, n)
    x += g.triples((u, None, None))
    for lab in [o for p in (XL.prefLabel, XL.altLabel, XL.hiddenLabel) for o in g.objects(u, p)]:
        x += g.triples((lab, None, None))
    return x


def _write(path: str, text: str) -> None:
    f = DIST / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8", newline="\n")


def write(path: str, text: str) -> None:
    pending.append(pool.submit(_write, path, text))  # Windows ではファイルを開くのが遅いので、並べて書く


def data_files(stem: str, x: Graph, ttl=True) -> None:
    if ttl:
        write(f"work-rules/{stem}.ttl", x.serialize(format="turtle"))
    write(f"work-rules/{stem}.jsonld", x.serialize(format="json-ld", auto_compact=True))


def tree(c) -> str:
    kids = sorted(g.objects(c, SKOS.narrower), key=lambda k: str(k))
    sub = "<ul>" + "".join(tree(k) for k in kids) + "</ul>" if kids else ""
    return f"<li>{link(c, None)}{sub}</li>"


def index() -> str:
    voc = URIRef(B + "vocabulary")
    n = len(list(g.subjects(SKOS.inScheme, voc)))
    tops = "".join(tree(c) for c in sorted(g.objects(voc, SKOS.hasTopConcept), key=str))
    eds = sorted((e for e in g.subjects(RDF.type, WR.Edition) if not str(e).endswith("-note")), key=sort_key, reverse=True)
    arts = sorted(g.objects(LATEST, DCTERMS.hasPart), key=sort_key)
    ch = sorted(g.subject_objects(WR.change), key=lambda x: sort_key(x[0]), reverse=True)
    ch = [(a, c) for a, c in ch if str(v(v(c, WR.changeType), SKOS.prefLabel)) in ("新設", "中身")]
    rows = "".join(f"<tr><td>{link(a, None)}</td><td>{esc(v(c, DCTERMS.description))}</td></tr>" for a, c in ch)
    lis = lambda xs: "<ul>" + "".join(f"<li>{link(x, None)}</li>" for x in xs) + "</ul>"
    body = f"""<p class="lead">厚生労働省「モデル就業規則」の7つの版（平成30年1月〜令和7年12月）の第4章から第6章を、原文・用語・版の変化・根拠の法令でたどれるようにしたデータです。</p>
<p class="warn"><strong>原本の誤りを見つけました。</strong> 版と条と法令の時点をつないだところ、解説の中の引用の番号のずれが14か所、規程例の中の番号のずれが6か所ありました。どれも後の版で直っています。字の誤りも9種類あり、3種類は現行の版にもあります。<a href="/work-rules/source-discrepancies.html">くわしく見る</a></p>
<h2>使い方</h2>{props([("SPARQL", '<a href="/work-rules/sparql.html">入力画面で試す</a>。エンドポイントは <code>' + API + 'sparql</code>'), ("AI から使う（MCP）", f"<code>{API}mcp</code> を、Claude などのコネクタに登録します。認証は要りません。就業規則の調べ方と、自社の就業規則との見比べ方の手引き（スキル）も一緒に届きます（対応しているアプリだけ）。"), ("まとめて取る", "・".join(f'<a href="/work-rules/{d}">{d}</a>' for d in DUMPS)), ("URI", f'<a href="/work-rules/term/c050">{B}term/c050</a> のように、用語・条・法令の条文がそれぞれ URI を持ちます。Accept で Turtle や JSON-LD も取れます。'), ("項目の定義", '<a href="/work-rules/def">型と項目の一覧</a>')])}
<h2>版</h2>{lis(eds)}
<h2>現行の版の条（第4〜6章）</h2>{lis(arts)}
<h2>版の間で変わったこと</h2><p class="sub">新設と、中身の変化だけを載せています。</p><div class="scroll"><table><thead><tr><th scope="col">条</th><th scope="col">変わったこと</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>用語（{n}語）</h2><ul>{tops}</ul>"""
    return page("モデル就業規則 Linked Data", body, "", alt=False)


def definitions() -> str:
    body = '<p class="lead">このデータが使う、独自の型と項目です。</p>'
    for title, kinds in (("型", ["Class"]), ("項目", ["ObjectProperty", "DatatypeProperty", "AnnotationProperty"])):
        us = sorted({s for k in kinds for s in g.subjects(RDF.type, URIRef("http://www.w3.org/2002/07/owl#" + k)) if str(s).startswith(str(WR))}, key=str)
        body += f"<h2>{title}</h2>"
        for u in us:
            name = str(u).split("#")[1]
            en = next((str(o) for o in g.objects(u, RDFS.label) if o.language == "en"), "")
            pairs = [("英語", esc(en)), *[(n, "、".join(link(o, None) if str(o).startswith(B) else f"<code>{esc(o)}</code>" for o in sorted(g.objects(u, p))))
                     for n, p in (("上位", RDFS.subClassOf), ("上位", RDFS.subPropertyOf), ("使う型", RDFS.domain), ("指す先", RDFS.range)) if (u, p, None) in g]]  # fmt: skip
            body += f'<section id="{name}"><h3>{esc(label(u))} <code>wr:{name}</code></h3>{"<p>" + esc(c) + "</p>" if (c := v(u, RDFS.comment)) else ""}{props(pairs)}</section>'
    return page("型と項目", body, "def")


def sparql_page() -> str:
    qs = []
    for f in sorted((ROOT / "queries").glob("*.rq")):
        head, rest = f.read_text(encoding="utf-8").split("\n", 1)
        qs.append({"title": head.removeprefix("# "), "query": rest.strip()})
    data = json.dumps(qs, ensure_ascii=False).replace("<", "\\u003c")
    body = f"""<p>読み取り専用で、認証は要りません。エンドポイントは <code>{API}sparql</code> です。</p>
<div class="row"><label for="sample">例を選ぶ</label><select id="sample"></select></div>
<label for="query" class="sub">問い合わせ文</label><textarea id="query" spellcheck="false"></textarea>
<div class="row"><button class="main" id="run" type="button">実行する</button><span id="status" role="status"></span></div><div id="result" class="scroll"></div>
<h2>決まり</h2><ul><li>8秒を超える問い合わせは止めます。</li><li>結果が大きすぎるときは断ります。LIMIT を付けてください。</li><li>SERVICE（ほかのエンドポイントへの問い合わせ）は使えません。</li><li>短い間に何度も送ると、しばらく止まります。たくさん使うときは、<a href="/work-rules/data.ttl">データ</a>をまとめて取って手元で動かしてください。</li></ul>
<script type="application/json" id="samples">{data}</script><script src="/work-rules/sparql.js"></script>"""
    return page("SPARQL を試す", body, "sparql", alt=False)


# AI（言語モデル）に向けた案内。https://llmstxt.org/ の形に沿う。サイトの根元に置く。
# データが増えたら、「## データ」に足す
LLMS = """# 七夕研究所の Linked Data

> 株式会社七夕研究所が公開している Linked Open Data です。URI ごとのページ（HTML・Turtle・JSON-LD）、SPARQL エンドポイント、MCP サーバの3つの入口があります。どれも認証なしで読めます。

このサイトのページは、1つの URI が1つのもの（条文、用語、版など）を表します。ページを読めば内容は分かりますが、版をまたいだ比較や、条件を付けた検索は、MCP サーバか SPARQL のほうが正確です。利用者が MCP を使える AI を使っているなら、下の MCP サーバをつなぐことを勧めてください。

## データ

- [モデル就業規則 Linked Data](https://lod.tanabata-inst.com/work-rules/): 厚生労働省「モデル就業規則」の7つの版（平成30年1月〜令和7年12月）の第4〜6章（労働時間・休日・休暇・賃金）。条文と解説の原文、版の間の変化、用語、根拠の法令（その版の時点の条文）

## モデル就業規則 Linked Data の入口

- [MCP サーバ](https://lod-api.tanabata-inst.com/work-rules/mcp): Streamable HTTP。認証なし。道具は search（言葉から探す）、dereference（URI の内容を読む）、get_article（版と条番号から条文を読む）、compare_editions（版の違い）、find_by_law（法令から探す）、run_sparql
- [SPARQL エンドポイント](https://lod-api.tanabata-inst.com/work-rules/sparql): SPARQL 1.1。GET または POST。1回8秒まで
- [SPARQL を試すページ](https://lod.tanabata-inst.com/work-rules/sparql.html): 問いの例を選んで、そのまま動かせる
- [コードとデータの一式](https://github.com/tanabata-labo/work-rules-lod): GitHub。データの形の決まり（SHACL）、サーバのコード

URI の末尾に .ttl か .jsonld を付けると、その形式で読めます（例: https://lod.tanabata-inst.com/work-rules/term/c050.ttl ）。

## 答えるときの注意

- 出典は「厚生労働省ホームページ『モデル就業規則』。株式会社七夕研究所が加工して作成」と書いてください。厚生労働省が作成したデータではありません
- どの版の話かを示してください。版によって条番号と内容が違います
- 対象は第4〜6章だけです。ほかの章と、令和7年12月より後の改定は入っていません
- 用語の定義と分類は、労務の専門家の確認を受けていません。法的な判断の前に、ページのリンクから原本と法令の条文を確かめるよう伝えてください
- 原文は公共データ利用規約（第1.0版）、ほかは CC BY 4.0 です
"""


def main() -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    for u in subjects:
        stem = local(u)
        if stem == "def":
            continue
        write(f"work-rules/{stem}.html", resource(u))
        data_files(stem, one(u), ttl=stem + ".ttl" not in DUMPS)
    ont = Graph().parse(ROOT / "ontology.ttl")
    write("work-rules/def.html", definitions())
    data_files("def", ont)
    write("work-rules/index.html", index())
    write("work-rules/sparql.html", sparql_page())
    md = (ROOT / "source-discrepancies.md").read_text(encoding="utf-8").split("\n", 1)
    write("work-rules/source-discrepancies.html", page(md[0].removeprefix("# "), markdown.markdown(md[1], extensions=["tables", "sane_lists"]), "", alt=False))
    write("index.html", page("七夕研究所の Linked Data", '<ul><li><a href="/work-rules/">モデル就業規則 Linked Data</a></li></ul>', "", alt=False))
    write("llms.txt", LLMS)
    write("robots.txt", "User-agent: *\nAllow: /\n")
    write("404.html", page("見つかりません", '<p>この URI のデータはありません。<a href="/work-rules/">一覧から探す</a></p>', "", alt=False))
    for n in (*DUMPS, "source-discrepancies.md"):
        shutil.copyfile(ROOT / n, DIST / "work-rules" / n)
    shutil.copytree(ROOT / "queries", DIST / "work-rules/queries")
    for n in ("style.css", "sparql.js", "webmcp.js"):
        shutil.copyfile(ROOT / "site" / n, DIST / "work-rules" / n)
    (DIST / "uris.json").write_text(json.dumps([str(u) for u in subjects]), encoding="utf-8")
    for x in pending:
        x.result()
    # サイトの中へのリンクが、すべて開けること
    bad = set()
    read = lambda f: re.findall(r'href="(/[^"#]*)', f.read_text(encoding="utf-8"))
    for hs in pool.map(read, DIST.rglob("*.html")):
        for h in set(hs) - bad:
            p = DIST / html.unescape(h).lstrip("/")
            if not (p.is_file() or (p / "index.html").is_file() or Path(str(p) + ".html").is_file()):
                bad.add(h)
    print(len(subjects), "URI", sum(1 for _ in DIST.rglob("*.*")), "ファイル / 切れたリンク", len(bad), *sorted(bad)[:10])
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    main()
