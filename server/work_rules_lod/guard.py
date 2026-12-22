"""外へ通信する問い合わせ（SERVICE）を見つける。

問い合わせの文字だけで決めず、worker.py でも通信そのものを塞ぐ（二重の守り）。
"""

import re

# 左から順に、IRI・文字列・注釈・エスケープを1つの塊として読み飛ばす。
# 「\\.」を最初に置くのは、名前の中の「\#」を注釈の始まりと取り違えないため
# （取り違えると、その後ろの SERVICE が隠れる）。
_SKIP = re.compile(
    r"""\\.
      | <[^<>"{}|^`\\\s]*>
      | \"\"\"(?:[^"\\]|\\.|"(?!""))*\"\"\"
      | '''(?:[^'\\]|\\.|'(?!''))*'''
      | "(?:[^"\\\n\r]|\\.)*"
      | '(?:[^'\\\n\r]|\\.)*'
      | \#[^\n\r]*""",
    re.VERBOSE | re.DOTALL,
)
_SERVICE = re.compile(r"(?<![:?$\w])service(?![\w:-])", re.IGNORECASE)


def uses_service(query: str) -> bool:
    return bool(_SERVICE.search(_SKIP.sub(" ", query)))
