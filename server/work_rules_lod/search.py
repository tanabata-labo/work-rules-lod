"""語彙検索。用語・条・法令の条文・版の間の変化を、言葉から探す。

用語には、検索専用の言い換え（entry_words.tsv）も使う。用語集そのものの別の表記とは分けてある。
次の3つを合わせて点を付ける。外部の検索サービスや埋め込みは使わない。
1. 名前（別の表記・よみを含む）との一致: 同じ、前方一致、一部を含む
2. 逆向きの一致: 「有休は何日もらえる」の中に「有休」という名前が入っている
3. 2文字ずつ区切った重なり: 名前と、日常語での意味・定義・注。珍しい並びほど重く見る
"""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

KINDS = {"term": "用語", "article": "条", "law": "法令の条文", "change": "版の間の変化"}
WEAK = 25  # これより低い点は「弱い一致」として返す
BODY = 30  # 原文に言葉がそのまま出てくるときの点
UNSURE = 60  # いちばん上がこれより低い検索は、言葉を記録する。独立の70問では、外れた12問のうち11問がここに入った


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"[\s()・、。「」?？!！,.]", "", s)
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)  # カタカナ → ひらがな


_KANA = re.compile("[ぁ-んー]+")


def grams(s: str) -> set[str]:
    """2文字ずつの並びと、漢字・英数字の1文字。ひらがなだけの並びは助詞や語尾が多いので、ほかがあれば捨てる。"""
    pairs = {s[i : i + 2] for i in range(len(s) - 1)}
    solid = {g for g in pairs if not _KANA.search(g)} | {c for c in s if "一" <= c <= "鿿"}
    return solid or pairs or {s}


@dataclass
class Doc:
    uri: str
    kind: str
    name: str
    names: list[str]  # name と別の表記・よみ
    texts: list[tuple[str, str]]  # (項目の名前, 本文)
    summary: str
    extra: dict = field(default_factory=dict)
    entry: list[str] = field(default_factory=list)  # 検索専用の言い換え
    bodies: list[tuple[str, str]] = field(default_factory=list)  # 原文。長いので、言葉がそのまま出てくるときだけ見る

    def __post_init__(self):
        self.n = [x for x in dict.fromkeys(norm(x) for x in [self.name, *self.names]) if x]
        self.official = len(self.n)
        self.n += [x for x in dict.fromkeys(norm(x) for x in self.entry) if x and x not in self.n]
        self.name_grams = [grams(x) for x in self.n]
        self.t = [(label, norm(x)) for label, x in self.texts if x]
        self.text_grams = [(label, grams(x)) for label, x in self.t]
        self.b = [(label, norm(x)) for label, x in self.bodies]

    def passage(self, word: str) -> str | None:
        """原文のうち、言葉が出てくるところの前後。"""
        for label, x in self.bodies:
            for line in x.split("\n"):
                if word in norm(line):
                    at = next((i for i in range(len(line)) if norm(line[i:]).startswith(word)), 0)
                    return f"{label}: {'…' if at > 40 else ''}{line[max(0, at - 40) : at + 80]}{'…' if at + 80 < len(line) else ''}"
        return None


class Index:
    def __init__(self, docs: list[Doc]):
        self.docs = docs
        df = Counter(g for d in docs for g in set().union(*d.name_grams, *(x for _, x in d.text_grams)))
        self.idf = {g: math.log(1 + len(docs) / n) for g, n in df.items()}
        self.unseen = math.log(1 + len(docs))

    def _cover(self, q: set[str], d: set[str]) -> float:
        w = lambda gs: sum(self.idf.get(g, self.unseen) for g in gs)
        return w(q & d) / w(q)

    def _score(self, d: Doc, word: str, q: set[str]) -> tuple[float, str]:
        best, why = 0.0, ""
        for i, (n, ng) in enumerate(zip(d.n, d.name_grams, strict=True)):
            if n == word:
                s = 100.0
            elif n.startswith(word):
                s = 60 + 20 * len(word) / len(n)
            elif word in n:
                s = 45 + 20 * len(word) / len(n)
            elif len(n) > 1 and n in word:
                s = 40 + 30 * len(n) / len(word)
            else:
                s = 40 * self._cover(q, ng)
            if i >= d.official:
                s *= 0.9  # 用語集にある名前を先に出す
            if s > best:
                best, why = s, "名前" if i == 0 else "別の表記・よみ" if i < d.official else "検索用の言い換え"
        text, label = 0.0, ""
        for (lab, t), (_, tg) in zip(d.t, d.text_grams, strict=True):
            s = 35.0 if word in t else 30 * self._cover(q, tg)
            if s > text:
                text, label = s, lab
        if len(word) > 1 and text < BODY and (found := next((lab for lab, t in d.b if word in t), None)):
            text, label = BODY, found
        return (best + text / 4, why) if best >= text else (text + best / 4, label)

    def search(self, query: str, kind: str | None, limit: int) -> tuple[int, list[tuple[float, str, Doc]]]:
        words = [w for w in (norm(x) for x in unicodedata.normalize("NFKC", query).split()) if w]
        if not words:
            return 0, []
        hits = []
        for d in self.docs:
            if kind and d.kind != kind:
                continue
            got = [self._score(d, w, grams(w)) for w in words]
            # 言い換えを並べても使えるように、いちばん合う語を主に、残りを少し足す
            top = max(got)
            score = top[0] + 0.3 * (sum(s for s, _ in got) - top[0])
            if d.kind == "term":
                score *= 1.1
            if score >= 10:
                hits.append((score, top[1], d))
        hits.sort(key=lambda h: (-h[0], h[2].uri))
        return len(hits), hits[:limit]
