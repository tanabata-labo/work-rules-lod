"""Lambda の入口。

アプリは呼び出しごとに組み直す。Mangum は毎回 lifespan を回すが、MCP の session manager は
1つにつき1回しか起動できず、使い回すと2回目から必ず落ちるため。データを読み込んだ子プロセス
（engine）は使い回すので、組み直しは軽い。
"""

import json
import logging
import time

from mangum import Mangum

from .app import create_app

log = logging.getLogger("work_rules_lod")
logging.getLogger().setLevel(logging.INFO)


def lambda_handler(event, context):
    start = time.perf_counter()
    res = Mangum(create_app(), lifespan="on")(event, context)
    http = event.get("requestContext", {}).get("http", {})
    # SPARQL の文と IP アドレスは記録しない。検索の言葉は、合い方の弱いものだけ tools.py が残す
    log.info(
        json.dumps(
            {
                "event": "http",
                "method": http.get("method"),
                "path": http.get("path"),
                "status": res.get("statusCode"),
                "ms": round((time.perf_counter() - start) * 1000),
            }
        )
    )
    return res
