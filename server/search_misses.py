"""合い方の弱かった検索の言葉を CloudWatch Logs から集め、言い換え表を足すときの材料にする。

使い方: AWS_PROFILE=... uv run python search_misses.py [日数。既定は30] > misses.tsv
正しく見つかったものも混じるので、「いちばん近かったもの」が合っているかを人か LLM が見て、外れだけを選ぶ。
出力: 回数<TAB>検索の言葉<TAB>いちばん近かったもの<TAB>その点
"""

import json
import os
import subprocess
import sys
import time
from collections import Counter

GROUP, REGION = "/aws/lambda/work-rules-lod", "ap-northeast-1"


def collect(messages: list[str]) -> list[tuple[int, str, str, int]]:
    count, best = Counter(), {}
    for m in messages:
        try:
            r = json.loads(m[m.index("{") :])
        except ValueError:
            continue
        if r.get("event") == "search_miss":
            count[r["query"]] += 1
            best[r["query"]] = (r["best"] or "", r["score"])
    return [(n, q, *best[q]) for q, n in sorted(count.items(), key=lambda x: (-x[1], x[0]))]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    cmd = ["aws", "logs", "filter-log-events", "--region", REGION, "--log-group-name", GROUP, "--output", "json"]
    cmd += ["--filter-pattern", '"search_miss"', "--start-time", str(int((time.time() - days * 86400) * 1000))]
    env = os.environ | {"PYTHONUTF8": "1", "AWS_CLI_OUTPUT_ENCODING": "UTF-8"}  # Windows では既定が CP932 になる
    got = json.loads(subprocess.run(cmd, check=True, stdout=subprocess.PIPE, env=env).stdout)
    for row in collect([e["message"] for e in got["events"]]):
        print(*row, sep="\t")
