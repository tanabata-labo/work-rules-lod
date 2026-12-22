# SPARQL エンドポイントと MCP サーバ

公開先は `https://lod-api.tanabata-inst.com` です。URI のページ（`https://lod.tanabata-inst.com`）とは経路を分けています。

AWS Lambda で動かす、読み取り専用のサーバです。前に Cloudflare Workers の中継（`edge/gateway.js`）を置きます。データは、このリポジトリの `data.ttl`・`vocabulary.ttl`・`ontology.ttl` をメモリに読み込みます。

| 口 | 内容 |
|---|---|
| `/work-rules/sparql` | SPARQL 1.1 Query（GET・POST）。結果は JSON・XML・CSV・TSV、CONSTRUCT は Turtle・JSON-LD など |
| `/work-rules/mcp` | MCP（Streamable HTTP）。認証は要らない |

## MCP の道具

| 道具 | すること |
|---|---|
| `search` | 言葉から、用語・条・法令の条文・版の間の変化を探す |
| `dereference` | URI が指すものの内容を返す |
| `run_sparql` | SPARQL を実行する |
| `get_article`・`compare_editions`・`find_by_law` | 版と条番号、2つの版の違い、法令の条から引く |

## 検索の仕組みと当たり具合

用語の名前・別の表記・よみとの一致、名前と定義などの2文字ずつの重なりで点を付けます。
日常の言い方（「給料日」「忌引き」など）は、検索専用の言い換え表 `work_rules_lod/entry_words.tsv` で用語へ導きます。
言い換え表は LLM が出した案をもとにした最初の版です。公開後に、下の記録を見ながら足していきます。公開データの用語集（`vocabulary.ttl`）には含めていません。

検索の作り手とは別に作った70の問い（`tests/search_holdout.tsv`）で、正解の用語が5位以内に入ったのは58問です。言い換え表を使わないと31問でした。
この70問に合わせた調整はしていません。測り直すときは `uv run python tests/eval_search.py` を実行します。

## 守り

- 中継が IP ごとに回数を数え、多すぎる相手を断ります（SPARQL は1分60回、MCP は1分300回まで）。
- 問い合わせは別のプロセスで動かし、8秒で止めます。
- SERVICE は断ります。Linux では、データを読み終えた子プロセスが新しい通信路を開けないようにもしています。
- 問い合わせは10,000文字、結果は約4.5MBまでです。
- 環境変数 `ORIGIN_SECRET` があるときは、同じ値の `x-origin-secret` ヘッダーが無い呼び出しを断ります。

## 記録するもの

- `search` で、用語などの名前にほぼそのまま合ったもの（60点以上）が**無かったとき**だけ、検索の言葉、`kind`、いちばん近かったものの名前と点を90日間残します。言い換え表を足すためです。メールアドレスと5桁以上の数字は伏せます。
- 呼び出しごとに、時刻、口、状態コード、かかった時間を残します。
- SPARQL の文、60点以上で合った検索の言葉、IP アドレスは、このサーバでは記録しません。

集めるときは `uv run python search_misses.py` を実行します（AWS の権限が要ります）。

## 手元で動かす

```sh
cd server
uv sync
uv run pytest
uv run uvicorn --factory work_rules_lod.app:create_app --port 8766
```

`uv run python build_zip.py` で、Lambda に置く zip を作ります。

URI ごとのページは `site/build_site.py` で作ります。URI の振り分け（CloudFront Function）は `edge/router.js` にあり、中継は `edge/gateway.js` にあります。どちらも `node --test edge/router.test.mjs edge/gateway.test.mjs` で確かめます。

## ライセンス

データは [CC BY 4.0](../LICENSE) です。`server/`・`site/`・`edge/` のコードは [MIT](../LICENSE-CODE) です。
