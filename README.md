# モデル就業規則 Linked Data（労働時間・休日・休暇・賃金）

厚生労働省「モデル就業規則」の7つの版（平成30年1月〜令和7年12月）の第4章から第6章を、用語・条・版の変化・根拠の法令でたどれるようにしたデータです。

> 出典：厚生労働省ホームページ「モデル就業規則」。このデータは、同資料をもとに株式会社七夕研究所が加工して作成したもので、**厚生労働省が作成したものではありません。** ライセンスは CC BY 4.0 です。

| ファイル | 中身 |
|---|---|
| `data.ttl` | 版、条、解説、版の間の変化、引用している法令の条文 |
| `vocabulary.ttl` | 用語136語（SKOS、SKOS-XL） |
| `ontology.ttl` | 型と項目 |
| `shapes.ttl` | データの形の決まり（SHACL） |
| `queries/` | 12の問いの SPARQL |
| [`server/`](server/README.md) | SPARQL エンドポイントと MCP サーバのコード |
| `site/`・`edge/` | URI ごとのページを作るコードと、形式の振り分け |
| [`source-discrepancies.md`](source-discrepancies.md) | 原本で見つかった、引用の番号のずれ |

## 答えられる問いの例

- 勤務間インターバルの条が加わったのは、どの版か（[Q01](queries/Q01.rq)）
- 労働基準法第37条を引いているのは、どの条か（[Q08](queries/Q08.rq)）
- 休暇は、法律の義務・労使協定・会社の任意のどれによるか（[Q10](queries/Q10.rq)）

`data.ttl`、`vocabulary.ttl`、`ontology.ttl` を1つのグラフに読み込んで使います。

```python
from rdflib import Graph

g = Graph()
for name in ("data.ttl", "vocabulary.ttl", "ontology.ttl"):
    g.parse(name)
for row in g.query(open("queries/Q08.rq", encoding="utf-8").read()):
    print(row.article)
```

## 原本の誤りが見つかりました

版・条・法令の時点をつないだことで、解説の中の引用の番号のずれが2種類・14か所見つかりました。どちらも後の版で直っています。くわしくは [source-discrepancies.md](source-discrepancies.md) を見てください。

## 作り方

書籍『Ontology Pipeline』が示す6つのステージの順（統制語彙、メタデータスキーマ、タクソノミー、シソーラス、オントロジー、ナレッジグラフ）に、図書館情報学の規格（ANSI/NISO Z39.19、SKOS、Dublin Core、IFLA LRM）に沿って作りました。候補は LLM が出し、人が承認しています。用語は国立国会図書館件名標目表に、根拠の条文は e-Gov 法令検索につないでいます。

## 使い方

- **URI を開く**: [https://lod.tanabata-inst.com/work-rules/](https://lod.tanabata-inst.com/work-rules/)。どの URI もブラウザで開けます。`Accept: text/turtle` か `application/ld+json` を付けると、その形で返ります。
- **SPARQL で引く**: `https://lod-api.tanabata-inst.com/work-rules/sparql`（SPARQL 1.1 の検索。読み取りだけ。認証は要りません）
- **AI から使う（MCP）**: `https://lod-api.tanabata-inst.com/work-rules/mcp`（Streamable HTTP。認証は要りません）。言葉からの検索、URI の内容の取得、SPARQL などの道具があります。
- 検索の言葉のうち、うまく合わなかったものは、検索を良くするために記録します。くわしくは [server/README.md](server/README.md) を見てください。

## 使う前に

- 用語の定義、分類、設ける根拠などの意味の判断は、**労務の専門家の確認を受けていません。**
- 条と解説が触れている用語（`dcterms:subject`）は、本文の文字の一致で機械的に付けたものです。
- 法的な判断には使わず、原本と法令を確かめてください。

## 出典とライセンス

- 厚生労働省「[モデル就業規則](https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/roudoukijun/zigyonushi/model/index.html)」。過去の版は国立国会図書館インターネット資料収集保存事業（WARP）から取得しました。版ごとの取得元は `data.ttl` に書いてあります。
- このデータは [CC BY 4.0](LICENSE) です。使うときは、上の「厚生労働省が作成したものではない」という表示も残してください。
- `server/`・`site/`・`edge/` のコードは [MIT](LICENSE-CODE) です。
