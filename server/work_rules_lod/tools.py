"""MCP の道具。答えには必ず、根拠の URI と版と注意書きを付ける。"""

import difflib
import json
import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from .engine import QueryError, engine
from .search import KINDS, UNSURE, WEAK, Doc, Index, norm

log = logging.getLogger("work_rules_lod")
B = "https://lod.tanabata-inst.com/work-rules/"
PRE = f"""PREFIX wr: <{B}def#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX xl: <http://www.w3.org/2008/05/skos-xl#>
PREFIX ndl: <http://ndl.go.jp/dcndl/terms/>
PREFIX lrmer: <http://iflastandards.info/ns/lrm/lrmer/>
PREFIX foaf: <http://xmlns.com/foaf/0.1/>
"""
NOTICE = (
    "出典：厚生労働省ホームページ「モデル就業規則」。株式会社七夕研究所が加工したもので、厚生労働省が作成した"
    "ものではない。対象は第4〜6章（労働時間・休日・休暇・賃金）だけ。用語の定義や分類は、労務の専門家の確認を"
    "受けていない。text は公表された原文（公共データ利用規約 第1.0版）で、誤りも直していない。＿は空欄、〔 〕は式と図の書き起こし。"
    "法的な判断の前に、page のリンクから原本と法令の条文を確かめること。"
)
LAWS = {
    "労働基準法": "322AC0000000049",
    "労基法": "322AC0000000049",
    "労働基準法施行規則": "322M40000100023",
    "労基則": "322M40000100023",
    "男女雇用機会均等法": "347AC0000000113",
    "均等法": "347AC0000000113",
    "育児・介護休業法": "403AC0000000076",
    "育児介護休業法": "403AC0000000076",
    "育介法": "403AC0000000076",
    "労働時間等設定改善法": "404AC0000000090",
    "最低賃金法": "334AC0000000137",
    "最低賃金法施行規則": "334M50002000016",
    "健康保険法": "211AC0000000070",
    "裁判員の参加する刑事裁判に関する法律": "416AC0000000063",
    "裁判員法": "416AC0000000063",
}


def q(text: str) -> list[dict[str, str]]:
    return engine.rows(PRE + text)


def out(**kw) -> dict:
    return {**{k: v for k, v in kw.items() if v not in (None, [], "")}, "notice": NOTICE}


@lru_cache(1)
def editions() -> list[dict[str, str]]:
    return q(
        """SELECT ?id ?name ?issued ?uri WHERE {
        ?uri a wr:Edition ; dcterms:identifier ?id ; wr:editionStatement ?name ; dcterms:issued ?issued ;
             dcterms:isVersionOf/a wr:RegulationWork } ORDER BY ?issued"""
    )


def edition(text: str | None) -> dict[str, str]:
    es = editions()
    t = re.sub(r"\s|の?版$", "", text or "").replace("年0", "年")
    if t in ("", "現行", "最新", "latest"):
        return es[-1]
    for e in es:
        if t in (e["id"], e["issued"], e["name"].removesuffix("版")):
            return e
    raise ValueError(f"版「{text}」はありません。使える版: " + "、".join(f"{e['id']}（{e['name']}）" for e in es))


@lru_cache(1)
def terms() -> dict[str, dict]:
    ts: dict[str, dict] = {}
    for r in q(
        """SELECT ?t ?name ?def ?yomi ?everyday WHERE {
        ?t a skos:Concept ; skos:prefLabel ?name ; skos:definition ?def ; xl:prefLabel/ndl:transcription ?yomi .
        OPTIONAL { ?t wr:everydaySense ?everyday } }"""
    ):
        ts[r["t"]] = {**r, "names": []}
    for r in q("SELECT ?t ?l WHERE { ?t skos:altLabel|skos:hiddenLabel ?l }"):
        ts[r["t"]]["names"].append(r["l"])
    return ts


@lru_cache(1)
def index() -> Index:
    docs = []
    entry = {}
    for line in (Path(__file__).parent / "entry_words.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            i, words = line.split("\t")
            entry[B + "term/" + i] = words.split("／")
    if missing := set(entry) - set(terms()):
        raise ValueError(f"entry_words.tsv に、用語集に無い番号があります: {missing}")
    notes: dict[str, list[str]] = {}
    for r in q("SELECT ?t ?x WHERE { ?t a skos:Concept ; skos:scopeNote|skos:historyNote|skos:note ?x }"):
        notes.setdefault(r["t"], []).append(r["x"])
    for u, t in terms().items():
        texts = [("定義", t["def"]), ("日常語での意味", t.get("everyday", "")), *[("注", x) for x in notes.get(u, [])]]
        extra = {"everyday_sense": t["everyday"]} if t.get("everyday") else {}
        docs.append(Doc(u, "term", t["name"], [t["yomi"], *t["names"]], texts, t["def"], extra, entry.get(u, [])))
    series: dict[str, dict] = {}  # 条は、版をまたぐまとまりごとに、いちばん新しい版の1つを返す
    for r in q(
        """SELECT ?s ?uri ?number ?title ?option ?edition WHERE { ?uri a wr:Article ; dcterms:isVersionOf ?s ;
        wr:articleNumber ?number ; dcterms:title ?title ; dcterms:isPartOf ?v . ?v wr:editionStatement ?edition ; dcterms:issued ?i .
        OPTIONAL { ?s wr:optionLabel ?option } } ORDER BY ?i"""
    ):
        series[r["s"]] = r
    est: dict[str, list[str]] = {}
    for r in q("SELECT ?a ?l WHERE { ?a a wr:Article ; wr:establishes/skos:prefLabel ?l }"):
        est.setdefault(r["a"], []).append(r["l"])
    said_in: dict[str, list[tuple[str, str]]] = {}
    for r in q("SELECT ?a ?x WHERE { ?a a wr:Article ; wr:sourceText ?x }"):
        said_in.setdefault(r["a"], []).append(("規程例の原文", r["x"]))
    for r in q("SELECT ?a ?x WHERE { ?c wr:explains ?a ; wr:sourceText ?x }"):
        said_in.setdefault(r["a"], []).append(("解説の原文", r["x"]))
    for r in series.values():
        head = f"第{r['number']}条 {r['title']}" + (f"（{r['option']}）" if r.get("option") else "")
        said = "、".join(est.get(r["uri"], []))
        docs.append(
            Doc(r["uri"], "article", head, [r["title"], f"第{r['number']}条"], [("定めている用語", said)], f"定めている用語: {said}", {"edition": r["edition"]}, bodies=said_in[r["uri"]])
        )
    for r in q(
        f"""SELECT ?uri ?n ?title ?x ?edition WHERE {{ ?uri a wr:ChapterIntro ; wr:chapterNumber ?n ; dcterms:title ?title ; wr:sourceText ?x ;
        dcterms:isPartOf ?v . ?v wr:editionStatement ?edition ; dcterms:identifier "{editions()[-1]["id"]}-note" }}"""
    ):
        head = f"第{r['n']}章 {r['title']}（前書き）"
        docs.append(Doc(r["uri"], "article", head, [], [], "章の初めの説明", {"edition": r["edition"]}, bodies=[("章の前書き", r["x"])]))
    laws: dict[str, dict] = {}  # 同じ条文は、いちばん新しい時点の1つを返す
    for r in q("SELECT ?uri ?title ?asof WHERE { ?uri a wr:LawProvision ; dcterms:title ?title ; wr:asOf ?asof } ORDER BY ?asof"):
        r["title"] = re.sub(r"（[\d-]+ 時点）$", "", r["title"])
        laws[r["title"]] = r
    docs += [Doc(r["uri"], "law", r["title"], [], [], f"{r['asof']} 時点の条文") for r in laws.values()]
    for r in q(
        """SELECT ?uri ?d ?number ?title ?edition WHERE { ?a wr:change ?uri ; wr:articleNumber ?number ; dcterms:title ?title ;
        dcterms:isPartOf/wr:editionStatement ?edition . ?uri dcterms:description ?d }"""
    ):
        docs.append(Doc(r["uri"], "change", f"{r['edition']} 第{r['number']}条 {r['title']}の変化", [], [("変わったこと", r["d"])], r["d"]))
    return Index(docs)


def _log_miss(query: str, kind: str | None, hits: list) -> None:
    """言い換え表を足す材料として、名前にほぼそのまま合ったもの以外の言葉を残す。集めるのは search_misses.py。"""
    s = re.sub(r"\S+@\S+", "＊", " ".join(query.split()))
    s = re.sub(r"\d(?:[\d-]{3,})\d", "＊", s)  # 電話番号など。年や条の番号（4桁まで）は残す
    score, _, d = hits[0] if hits else (0, "", None)
    row = {"event": "search_miss", "query": s, "kind": kind, "best": d and d.name, "score": round(score)}
    log.info(json.dumps(row, ensure_ascii=False))


def search(query: str, kind: str | None = None, limit: int = 10) -> dict:
    """言葉から、用語・条・法令の条文・版の間の変化を探す。何かを調べるときは、まずこれを使う。

    用語の名前だけでなく、別の表記、よみ、日常語での意味、定義、注、現行の版の原文と解説も見る。文のままでもよい（例: 有休は何日もらえる）。
    見つからないときや弱い一致（weak）だけのときは、法令や就業規則での言い方に言い換え、空白で並べて探し直す
    （例: 「忌引き」→「慶弔 近親者の死亡」）。1つでも合えば候補に出る。kind は term（用語）、article（条）、law（法令の条文）、
    change（版の間の変化）のどれか。省くと全部。見つけた uri を dereference に渡すと、くわしい内容が得られる。
    用語などの名前にほぼそのまま合ったもの以外の言葉は、検索を良くするために記録する。氏名などの個人の情報は入れないこと。
    """
    if not query.strip():
        raise ValueError("探す言葉を入れてください。")
    if len(query) > 200:
        raise ValueError("探す言葉は200文字までです。")
    if kind and kind not in KINDS:
        raise ValueError("kind は " + "、".join(KINDS) + " のどれかにしてください。")
    total, hits = index().search(query, kind, max(1, min(limit, 50)))
    words = [w for w in map(norm, query.split()) if len(w) > 1]
    found = [
        {"name": d.name, "kind": KINDS[d.kind], "uri": d.uri, "summary": d.summary, **d.extra, "matched": why, "score": round(s)}
        | ({"passage": p} if (p := next((x for w in words if (x := d.passage(w))), None)) else {})
        | ({"weak": True} if s < WEAK else {})
        for s, why, d in hits
    ]
    if not hits or hits[0][0] < UNSURE:
        _log_miss(query, kind, hits)
    message = None
    if not hits or hits[0][0] < WEAK:
        message = "はっきり合うものがありません。法令や就業規則での言い方に言い換えて、探し直してください。"
    return out(total=total, results=found, message=message)


def _term(u: str) -> dict:
    t = terms()[u]
    one = lambda p: [r["x"] for r in q(f"SELECT DISTINCT ?x WHERE {{ <{u}> {p} ?x }} ORDER BY ?x")]
    laws = q(
        f"""SELECT DISTINCT ?title ?p ?page ?uri WHERE {{ VALUES ?p {{ wr:definedByLaw wr:legalBasis wr:excludableFromPremiumBase }}
        <{u}> ?p ?uri . ?uri dcterms:title ?title ; foaf:page ?page }} ORDER BY ?title"""
    )
    role = {"definedByLaw": "語を定義している", "legalBasis": "制度の根拠", "excludableFromPremiumBase": "割増賃金の基礎から除ける根拠"}
    old = q(
        f"""SELECT ?name ?edition WHERE {{ <{u}> xl:altLabel ?l .
        ?l xl:literalForm ?name ; wr:replacedIn/wr:editionStatement ?edition }}"""
    )
    est = q(
        f"""SELECT ?edition ?article ?option ?title ?uri WHERE {{ ?uri wr:establishes <{u}> ; wr:articleNumber ?article ;
        dcterms:title ?title ; dcterms:isPartOf ?v . ?v wr:editionStatement ?edition ; dcterms:issued ?i .
        OPTIONAL {{ ?uri dcterms:isVersionOf/wr:optionLabel ?option }} }} ORDER BY ?i ?article ?option"""
    )
    return out(
        term=t["name"],
        uri=u,
        reading=t["yomi"],
        definition=t["def"],
        scope_note=one("skos:scopeNote"),
        everyday_sense=t.get("everyday"),
        history_note=one("skos:historyNote"),
        note=one("skos:note"),
        other_names=t["names"],
        old_names=[{"name": r["name"], "replaced_in": r["edition"]} for r in old],
        broader=one("skos:broader/skos:prefLabel"),
        narrower=one("skos:narrower/skos:prefLabel"),
        easily_confused_with=one("wr:easilyConfusedWith/skos:prefLabel"),
        related=one("skos:related/skos:prefLabel"),
        ground=one("wr:ground/skos:prefLabel"),
        laws=[{"law": r["title"], "role": role[r["p"].split("#")[1]], "page": r["page"], "uri": r["uri"]} for r in laws],
        established_by=est,
        ndl_subjects=one("(skos:exactMatch|skos:closeMatch|skos:broadMatch|skos:relatedMatch)"),
    )


def _commentaries(uris: list[str]) -> list[dict]:
    """条の解説。1つの解説が、いくつもの条をまとめて扱うことがある。"""
    rows = q(
        f"""SELECT DISTINCT ?uri ?title ?text ?page WHERE {{ VALUES ?a {{ {" ".join(f"<{u}>" for u in uris)} }}
        ?uri wr:explains ?a ; dcterms:title ?title ; wr:sourceText ?text ; foaf:page ?page }} ORDER BY ?uri"""
    )
    return [{**r, "explains": [x["x"] for x in q(f"SELECT ?x WHERE {{ <{r['uri']}> wr:explains ?x }} ORDER BY ?x")]} for r in rows]


def _article(uri: str) -> dict:
    base = q(
        f"""SELECT ?number ?title ?option ?edition ?option_caption ?text ?page WHERE {{ <{uri}> wr:articleNumber ?number ;
        dcterms:title ?title ; wr:sourceText ?text ; foaf:page ?page ; dcterms:isPartOf/wr:editionStatement ?edition .
        OPTIONAL {{ <{uri}> wr:optionCaption ?option_caption }}
        OPTIONAL {{ <{uri}> dcterms:isVersionOf/wr:optionLabel ?option }} }}"""
    )[0]
    laws = lambda s: q(f"SELECT DISTINCT ?law ?page WHERE {{ {s} wr:cites ?l . ?l dcterms:title ?law ; foaf:page ?page }} ORDER BY ?law")
    col = lambda s: [r["x"] for r in q(f"SELECT DISTINCT ?x WHERE {{ {s} }} ORDER BY ?x")]
    return {
        **base,
        "uri": uri,
        "establishes": col(f"<{uri}> wr:establishes/skos:prefLabel ?x"),
        "laws_cited_in_rule": laws(f"<{uri}>"),
        "laws_cited_in_commentary": laws(f"?n wr:explains <{uri}> . ?n"),
        "changes_from_previous_edition": q(
            f"""SELECT ?type ?paragraph ?description WHERE {{ <{uri}> wr:change ?c . ?c wr:changeType/skos:prefLabel ?type ;
            dcterms:description ?description . OPTIONAL {{ ?c wr:paragraph ?paragraph }} }}"""
        ),
        "notes_on_source_errors": col(f"?n wr:explains <{uri}> ; skos:note ?x"),
        "number_in_each_edition": q(
            f"""SELECT ?edition ?number WHERE {{ <{uri}> dcterms:isVersionOf ?s . ?a dcterms:isVersionOf ?s ;
            a wr:Article ; wr:articleNumber ?number ; dcterms:isPartOf ?v . ?v wr:editionStatement ?edition ; dcterms:issued ?i }} ORDER BY ?i"""
        ),
    }


PREFIXES = {
    "wr:": B + "def#",
    "dcterms:": "http://purl.org/dc/terms/",
    "skos:": "http://www.w3.org/2004/02/skos/core#",
    "xl:": "http://www.w3.org/2008/05/skos-xl#",
    "foaf:": "http://xmlns.com/foaf/0.1/",
}


def _short(uri: str) -> str:
    return next((k + uri[len(v) :] for k, v in PREFIXES.items() if uri.startswith(v)), uri)


def _expand(uri: str) -> str:
    u = uri.strip().strip("<>")
    if u.startswith("wr:"):
        u = B + "def#" + u[3:]
    u = u.replace("http://lod.", "https://lod.", 1)
    if not re.match(r"https?:", u):
        u = B + u.removeprefix("/").removeprefix("work-rules/")
    if not u.startswith(B):
        raise ValueError(f"このデータの URI（{B}…）だけを引けます。ほかのサイトには取りに行きません。")
    if re.search(r"[<>\"{}|^`\\\s]", u):
        raise ValueError("URI の書き方に誤りがあります。")
    return re.sub(r"\.(html|ttl|jsonld)$", "", u) if "/file/" not in u else re.sub(r"(\.\w+)\.(html|ttl|jsonld)$", r"\1", u)


def _links(rows: list[dict[str, str]]) -> dict[str, list]:
    d: dict[str, list] = {}
    for r in rows:
        d.setdefault(_short(r["p"]), []).append({"name": r["l"], "uri": r["x"]} if r.get("l") else r["x"])
    return {k: v if len(v) <= 30 else [*v[:30], f"ほか {len(v) - 30} 件。run_sparql で取れます。"] for k, v in d.items()}


def dereference(uri: str) -> dict:
    """URI が指すものの内容を返す（デリファレンス）。search などの答えにある uri をそのまま渡す。

    用語なら、定義、日常語との違い、取り違えやすい語、上位・下位、根拠の法令、定めている条。条なら、原文と解説、
    定めている用語、引いている法令、前の版からの変化、版ごとの条番号、原本の誤りについての注。page は人が読むページで、
    法令は e-Gov のその時点の条文、条は公表の PDF のそのページが開く。版、法令の条文、変化、表記、項目の定義
    （wr:establishes など）も引ける。properties はこの URI から出るつながり、referenced_by はこの URI を指すつながり。
    「term/c050」のように、https://lod.tanabata-inst.com/work-rules/ を省いてもよい。
    """
    u = _expand(uri)
    name = "skos:prefLabel|dcterms:title|xl:literalForm|wr:editionStatement|<http://www.w3.org/2000/01/rdf-schema#label>"
    doc = u.split("#")[0]
    docs = {"html": doc + ".html", "turtle": doc + ".ttl", "json_ld": doc + ".jsonld"}
    if u in terms():
        return out(kind="用語", **_term(u), documents=docs)
    rows = q(f"SELECT ?p ?x (SAMPLE(?n) AS ?l) WHERE {{ <{u}> ?p ?x . OPTIONAL {{ ?x {name} ?n }} }} GROUP BY ?p ?x ORDER BY ?p ?x")
    if not rows:
        raise ValueError(f"{u} はデータにありません。search で探してください。")
    types = [r["x"] for r in rows if r["p"].endswith("#type")]
    if B + "def#Article" in types:
        return out(kind="条", **_article(u), commentary=_commentaries([u]), documents=docs)
    back = q(f"SELECT ?p ?x (SAMPLE(?n) AS ?l) WHERE {{ ?x ?p <{u}> . OPTIONAL {{ ?x {name} ?n }} }} GROUP BY ?p ?x ORDER BY ?p ?x")
    return out(
        uri=u,
        kind=[_short(x) for x in types],
        properties=_links([r for r in rows if not r["p"].endswith("#type")]),
        referenced_by=_links(back) or None,
        documents=docs,
    )


def get_article(
    number: int | None = None, title: str | None = None, edition_id: str | None = None, include_commentary: bool = True
) -> dict:
    """ある版の、規程例の条の原文と解説。番号（number）か、見出しの一部（title）で引く。edition_id を省くと現行の版。

    原文（text）、公表の PDF のそのページ（page）、定めている用語、引いている法令とその条文が開くリンク、前の版からの変化、
    版ごとの条番号、原本の誤りについての注も返す。答えるときは、原文から引用し、リンクを添えること。
    条の番号は版によって違うので、版をまたぐときは title で引くとよい。解説が要らないときは include_commentary を false にする。
    """
    e = edition(edition_id)
    if number is None and not title:
        raise ValueError("number か title のどちらかを入れてください。")
    rows = q(
        f"""SELECT ?a ?number ?title ?option WHERE {{ ?a a wr:Article ; dcterms:isPartOf <{e["uri"]}> ; wr:articleNumber ?number ;
        dcterms:title ?title . OPTIONAL {{ ?a dcterms:isVersionOf/wr:optionLabel ?option }} }} ORDER BY ?number ?option"""
    )
    hit = [
        r["a"] for r in rows if (number is None or int(r["number"]) == number) and (not title or norm(title) in norm(r["title"]))
    ]
    if not hit:
        have = "、".join(dict.fromkeys(f"第{r['number']}条 {r['title']}" for r in rows))
        raise ValueError(f"{e['name']} に当たる条がありません。この版の条: {have}")
    notes = _commentaries(hit[:5]) if include_commentary else None
    return out(articles=[_article(a) for a in hit[:5]], commentary=notes, more=len(hit) - 5 if len(hit) > 5 else None)


def _lines(text: str) -> dict[str, str]:
    """行ごとの原文。鍵は、全角と半角、空白、行の頭の条番号の違いを除いたもの。"""
    key = lambda s: re.sub(r"\s|^第\d+条", "", unicodedata.normalize("NFKC", s))
    return {k: s for s in text.split("\n") if (k := key(s)) and not re.fullmatch(r"[|-]+", k)}


def _text_changes(a: dict, b: dict, kind: str) -> list[dict]:
    label = "wr:articleNumber ?number ;" if kind == "Article" else ""
    get = lambda e, suffix: {
        r["s"]: r
        for r in q(
            f"""SELECT ?s ?number ?option ?title ?text ?page ?uri WHERE {{ ?uri a wr:{kind} ; {label} dcterms:isVersionOf ?s ;
            dcterms:isPartOf <{e["uri"]}{suffix}> ; dcterms:title ?title ; wr:sourceText ?text ; foaf:page ?page .
            OPTIONAL {{ ?s wr:optionLabel ?option }} }} ORDER BY ?uri"""
        )
    }
    x, y = (get(e, "" if kind == "Article" else "-note") for e in (a, b))
    out_ = []
    for s, n in y.items():
        o = x.get(s)
        p, c = _lines(o["text"]) if o else {}, _lines(n["text"])
        ops = [k for k in difflib.SequenceMatcher(None, list(p), list(c), autojunk=False).get_opcodes() if k[0] != "equal"]
        if not ops:
            continue
        old, new = list(p.values()), list(c.values())
        row = {k: n[k] for k in ("number", "option", "title", "page", "uri") if k in n}
        if o:
            row |= {"passages": [{"old": old[i:j], "new": new[k:m]} for _, i, j, k, m in ops], "old_page": o["page"]}
        else:
            row |= {"passages": [], "message": "新しくできた。原文は get_article か dereference で読める。"}
        out_.append(row)
    return out_


def compare_editions(old: str, new: str | None = None, include_commentary: bool = False) -> dict:
    """2つの版の間で、規程例の第4〜6章に加わった・変わったこと。new を省くと現行の版まで。

    版は r07-12、令和7年12月、2025-12 のどの形でも指定できる。changes は、人が確かめた変化の説明。text_changes は、
    原文を機械で比べて違った行の、前（old）と後（new）。条番号のずれによる違いも出る。
    include_commentary を true にすると、解説の原文の違い（commentary_changes）も返す（長くなる）。
    """
    a, b = edition(old), edition(new)
    if a["issued"] > b["issued"]:
        a, b = b, a
    ch = q(
        f"""SELECT ?edition ?article ?option ?title ?type ?paragraph ?description ?uri WHERE {{
        ?x wr:change ?uri ; wr:articleNumber ?article ; dcterms:title ?title ; dcterms:isPartOf ?v .
        ?v wr:editionStatement ?edition ; dcterms:issued ?i . FILTER(STR(?i) > "{a["issued"]}" && STR(?i) <= "{b["issued"]}")
        ?uri wr:changeType/skos:prefLabel ?type ; dcterms:description ?description .
        OPTIONAL {{ ?uri wr:paragraph ?paragraph }} OPTIONAL {{ ?x dcterms:isVersionOf/wr:optionLabel ?option }} }}
        ORDER BY ?i ?article ?option"""
    )
    moved = q(
        f"""SELECT DISTINCT ?title ?old ?new WHERE {{ ?s a wr:ArticleSeries ; dcterms:title ?title .
        ?p dcterms:isVersionOf ?s ; dcterms:isPartOf <{a["uri"]}> ; wr:articleNumber ?old .
        ?n dcterms:isVersionOf ?s ; dcterms:isPartOf <{b["uri"]}> ; wr:articleNumber ?new . FILTER(?old != ?new) }} ORDER BY ?new"""
    )
    texts = _text_changes(a, b, "Article")
    notes = _text_changes(a, b, "Commentary") if include_commentary else None
    none = None if ch or texts or notes else "変わったところはありません。"
    return out(
        **{"from": a["name"], "to": b["name"]}, changes=ch, renumbered=moved, text_changes=texts, commentary_changes=notes, message=none
    )


def find_by_law(law: str, article: str, edition_id: str | None = None) -> dict:
    """法令の条から、それを引いている規程例の条・解説と、それを根拠とする用語を探す。

    law は法令名（労働基準法、労基法など）か e-Gov の法令ID。article は「37」「第37条」「32条の4」など。
    law_page は、その時点の条文が開く e-Gov のページ。
    """
    i = LAWS.get(law.strip(), law.strip())
    if i not in LAWS.values():
        raise ValueError(f"法令「{law}」はデータにありません。使える法令: " + "、".join(LAWS))
    m = re.fullmatch(r"第?(\d+)(?:条)?((?:[の_]\d+)*)(?:条)?(?:第?\d+項)?", article.strip())
    if not m:
        raise ValueError("article は「37」「第37条」「32条の4」の形で入れてください。")
    name = f"第{m[1]}条{m[2].replace('_', 'の')}"
    e = edition(edition_id)
    rows = q(
        f"""SELECT DISTINCT ?where ?number ?title ?law ?law_page ?uri WHERE {{ ?p wr:lawId "{i}" ; wr:lawArticle "{name}" ;
        dcterms:title ?law ; foaf:page ?law_page .
        {{ ?uri wr:cites ?p . BIND("規程例" AS ?where) }}
        UNION {{ ?n wr:cites ?p ; wr:explains ?uri . BIND("解説" AS ?where) }}
        ?uri a wr:Article ; dcterms:isPartOf <{e["uri"]}> ; wr:articleNumber ?number ; dcterms:title ?title }} ORDER BY ?number ?law"""
    )
    ts = q(
        f"""SELECT DISTINCT ?term ?uri ?law ?law_page WHERE {{ ?p wr:lawId "{i}" ; wr:lawArticle "{name}" ; dcterms:title ?law ;
        foaf:page ?law_page .
        ?uri wr:legalBasis|wr:definedByLaw|wr:excludableFromPremiumBase ?p ; skos:prefLabel ?term }} ORDER BY ?term"""
    )
    none = None if rows or ts else "この条を引いている条も、根拠とする用語もありません。"
    return out(law=f"{law} {name}", edition=e["name"], cited_by=rows, terms=ts, message=none)


def run_sparql(query: str) -> dict:
    """SPARQL 1.1 の SELECT・ASK・CONSTRUCT を実行する（読み取りだけ）。ほかの道具で足りないときに使う。

    型: wr:Edition（版。dcterms:identifier は r07-12 など）、wr:Article（版の条。wr:articleNumber、dcterms:isPartOf 版、
    dcterms:isVersionOf 条の系列）、wr:Commentary（解説。wr:explains 条）、wr:Change（wr:changeType、wr:paragraph）、
    wr:LawProvision（wr:lawId、wr:lawArticle「第37条」、wr:lawParagraph、wr:asOf）、skos:Concept（用語）。
    つながり: 条 wr:establishes 用語、条・解説 wr:cites 法令の条文、条 wr:change 変化、用語 wr:legalBasis 法令の条文、
    用語 wr:ground 設ける根拠、用語 wr:easilyConfusedWith 用語。
    原文: 条・解説・章の前書き（wr:ChapterIntro）の wr:sourceText。人が読むページ: 条・解説・法令の条文の foaf:page。wr: は https://lod.tanabata-inst.com/work-rules/def#。
    wr:・dcterms:・skos:・xl:・lrmer:・foaf: は宣言しなくてよい。結果が大きくなるときは LIMIT を付ける。
    """
    # 宣言が重なっても誤りにならないので、いつも前に付ける
    media, body = engine.run(PRE + query)
    if len(body) > 200_000:
        raise ValueError("結果が大きすぎます。LIMIT を付けるか、条件を絞ってください。")
    return out(media_type=media, result=body)


ALL = (search, dereference, run_sparql, get_article, compare_editions, find_by_law)


def register(server) -> None:
    from functools import wraps

    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    def wrap(f):
        @wraps(f)
        def g(*a, **k):
            try:
                return f(*a, **k)
            except (ValueError, QueryError) as e:
                raise ToolError(str(e)) from None

        return g

    for f in ALL:
        hint = ToolAnnotations(read_only_hint=True, open_world_hint=False)
        server.tool(annotations=hint)(wrap(f))
