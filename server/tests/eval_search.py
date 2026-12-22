"""語彙検索の当たり具合を表示する。使い方: uv run python tests/eval_search.py"""

import sys
from pathlib import Path

import search_cases as c

from work_rules_lod import tools

sys.stdout.reconfigure(encoding="utf-8")


def rank(query: str, want: str) -> int:
    names = [r["name"] for r in tools.search(query, limit=10).get("results", [])]
    return next((i for i, n in enumerate(names, 1) if n == want or n.endswith(" " + want) or n.startswith(want + "第")), 0)


def holdout() -> list[tuple[str, list[str]]]:
    """検索の作り手とは別に、用語集だけを見て作った問い（search_holdout.tsv）。"""
    f = Path(__file__).parent / "search_holdout.tsv"
    rows = [line.split("\t") for line in f.read_text(encoding="utf-8").splitlines() if line]
    return [(q, w.split("|")) for q, w in rows]


if __name__ == "__main__":
    for title in ("EXACT", "EVERYDAY", "OTHER"):
        got = [(q, w, rank(q, w)) for q, w in getattr(c, title)]
        print(title, "1位", sum(r == 1 for *_, r in got), "3位以内", sum(0 < r <= 3 for *_, r in got), "/", len(got))
        for q, w, r in got:
            if not 0 < r <= 3:
                print("  ", q, "→", w, "| 順位", r or "なし", "|", [x["name"] for x in tools.search(q, limit=3).get("results", [])])
    got = [(q, ws, min((r for w in ws if (r := rank(q, w))), default=0)) for q, ws in holdout()]
    print("独立の問い", *(f"{k}位以内 {sum(0 < r <= k for *_, r in got)}" for k in (1, 3, 5, 10)), "/", len(got))
    for q, ws, r in got:
        if not 0 < r <= 5:
            print("  ", q, "→", ws, "| 順位", r or "なし", "|", [x["name"] for x in tools.search(q, limit=3).get("results", [])])
    tools.engine.close()
