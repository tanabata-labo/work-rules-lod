"""問い合わせを実行する子プロセス。標準入力の1行（JSON）に、標準出力の1行（JSON）で答える。

別プロセスにするのは、重い問い合わせを途中で止める手段が pyoxigraph に無く、
プロセスごと止めるしかないため（engine.py が時間を計って止める）。
"""

import json
import os
import sys
from pathlib import Path

import pyoxigraph as ox

FILES = ("data.ttl", "text.ttl", "vocabulary.ttl", "ontology.ttl")
#: 結果の大きさの上限。Lambda の応答は 6MB までなので、その手前に置く
MAX_BYTES = 4_500_000

ROWS = {
    "application/sparql-results+json": ox.QueryResultsFormat.JSON,
    "application/sparql-results+xml": ox.QueryResultsFormat.XML,
    "text/csv": ox.QueryResultsFormat.CSV,
    "text/tab-separated-values": ox.QueryResultsFormat.TSV,
}
GRAPHS = {
    "text/turtle": ox.RdfFormat.TURTLE,
    "application/n-triples": ox.RdfFormat.N_TRIPLES,
    "application/ld+json": ox.RdfFormat.JSON_LD,
    "application/rdf+xml": ox.RdfFormat.RDF_XML,
}


def data_dir() -> Path:
    env = os.environ.get("WORK_RULES_DATA")
    here = Path(__file__).resolve()
    for p in [Path(env)] if env else [here.parents[1] / "data", here.parents[2]]:
        if (p / FILES[0]).exists():
            return p
    raise FileNotFoundError("data.ttl が見つからない")


def lock_down() -> None:
    """データを読み終えたら、新しいファイルも通信路も開けないようにする（Linux だけ）。"""
    try:
        import resource
    except ImportError:  # Windows の手元の実行
        return
    used = len(os.listdir("/proc/self/fd"))
    top = max(int(x) for x in os.listdir("/proc/self/fd")) if used else 2
    os.closerange(3, top + 1)
    resource.setrlimit(resource.RLIMIT_NOFILE, (3, 3))


def pick(accept: list[str], table: dict, default: str) -> str:
    for a in accept:
        if a in table:
            return a
    return default


def answer(store: ox.Store, req: dict) -> dict:
    try:
        result = store.query(req["query"])
        if isinstance(result, ox.QueryTriples):
            media = pick(req["accept"], GRAPHS, "text/turtle")
            body = result.serialize(format=GRAPHS[media])
        else:
            media = pick(req["accept"], ROWS, "application/sparql-results+json")
            if isinstance(result, ox.QueryBoolean) and ROWS[media] not in (
                ox.QueryResultsFormat.JSON,
                ox.QueryResultsFormat.XML,
            ):
                media = "application/sparql-results+json"
            body = result.serialize(format=ROWS[media])
    except (SyntaxError, ValueError) as e:
        return {"status": 400, "error": f"問い合わせの書き方に誤りがあります: {e}"}
    except (OSError, RuntimeError) as e:
        return {"status": 400, "error": f"問い合わせを実行できませんでした: {e}"}
    if len(body) > MAX_BYTES:
        return {"status": 413, "error": "結果が大きすぎます。LIMIT を付けるか、条件を絞ってください。"}
    return {"status": 200, "media": media, "body": body.decode("utf-8")}


def main() -> None:
    store = ox.Store()
    for name in FILES:
        store.load(path=str(data_dir() / name), format=ox.RdfFormat.TURTLE)
    lock_down()
    out = sys.stdout.buffer
    out.write(b'{"ready": true}\n')
    out.flush()
    for line in sys.stdin.buffer:
        out.write(json.dumps(answer(store, json.loads(line))).encode() + b"\n")
        out.flush()


if __name__ == "__main__":
    main()
