# データ仕様

BriefBot が保存するデータと、外部サービスとやり取りするデータの形式をまとめます。
BriefBot はデータベースを持たず、保存するのは通知履歴ファイルだけです。

---

## 1. 通知履歴（`.briefbot/history.json`）

実行をまたいだ重複排除に使うファイルです。GitHub Actions ではキャッシュで実行間に引き継ぎます（[BACKEND.md](BACKEND.md)）。

| 項目 | 内容 |
|---|---|
| 場所 | `settings.yaml` の `history.path`（既定 `.briefbot/history.json`）。`.gitignore` でコミット対象外 |
| 文字コード | UTF-8（JSON） |
| 保持期間 | 通知から `history.retention_hours`（既定 24 時間）。読み込み時に古い項目を捨てる |
| 書き込み | Discord への投稿に成功したジャンルの項目だけを追記し、実行の最後に一時ファイル経由で置き換える。ドライランでは書かない |

### 形式

```json
{
 "version": 1,
 "entries": [
  {
   "genre": "it-security",
   "normalized_url": "https://example.com/news/123",
   "title": "〇〇社が新製品を発表",
   "summary": "〇〇社は 12 月 21 日、…",
   "notified_at": "2026-12-22T05:41:03.123456+09:00"
  }
 ]
}
```

| 項目 | 型 | 内容 |
|---|---|---|
| `version` | 整数 | 形式のバージョン。現在は `1` のみ |
| `entries` | 配列 | 通知した記事の一覧 |
| `entries[].genre` | 文字列 | 通知したジャンル ID |
| `entries[].normalized_url` | 文字列 | 正規化した記事の URL（下記）。ファイル内で重複しない |
| `entries[].title` | 文字列 | 通知した日本語の見出し |
| `entries[].summary` | 文字列 | 通知した日本語の要約 |
| `entries[].notified_at` | 日時（ISO 8601、タイムゾーン付き） | 通知した日時（実行開始時刻） |

- 1 件の通知で同じ出来事の記事を複数まとめた場合は、代表記事と所属記事の **URL ごとに 1 項目** を記録します（見出し・要約は同じ）
- 使い方は 2 つです
  - 収集した記事の正規化 URL が `entries` にあれば、Gemini に送る前に除外する
  - 同じジャンルの見出しと要約（重複はまとめる）を第 2 段のプロンプトに渡し、同じ出来事を再通知しない
- ファイルがない・読み込めない・形式が違う場合は、警告して履歴なしで動作します（実行は止まりません）
- 未知の項目があると形式が違うとみなします。形式を変える場合は `version` を上げてください

### URL の正規化

| 処理 | 例 |
|---|---|
| scheme・ホストを小文字にする | `HTTPS://Example.COM/a` → `https://example.com/a` |
| 既定のポートを除く | `https://example.com:443/a` → `https://example.com/a` |
| フラグメントを除く | `/a#section` → `/a` |
| パス末尾のスラッシュを除く | `/a/` → `/a`（パスの大文字・小文字は区別したまま） |
| トラッキング用のパラメータを除く | `utm_*`、`fbclid`、`gclid`、`dclid`、`gbraid`、`wbraid`、`yclid`、`msclkid`、`igshid`、`mc_cid`、`mc_eid`、`_hsenc`、`_hsmi`、`mkt_tok` |
| 残りのクエリを並べ替える | `?b=2&a=1` → `?a=1&b=2` |

---

## 2. 記事データ（実行中のみ）

フィードから取り出した記事は、実行中だけメモリに持ちます（`models.py`）。

| モデル | 主な項目 | 内容 |
|---|---|---|
| `Article` | `id`、`title`、`url`、`normalized_url`、`published_at`、`summary`、`source` | 収集した記事。`id` は実行内で一意な短い ID（`a1`, `a2`, …）。`summary` は HTML を除去して 800 文字以内にした本文概要 |
| `ScoredArticle` | `article`、`genre`、`importance` | 第 1 段でジャンルと重要度（1〜5）が付いた記事 |
| `DigestItem` | `genre`、`title`、`summary`、`importance`、`url`、`source_name`、`published_at`、`related_count`、`member_urls` | 通知する項目。`title` / `summary` は Gemini、それ以外は代表記事の元データ |

---

## 3. Gemini とやり取りするデータ

JSON スキーマ（pydantic モデルから生成）を指定して呼び出し、応答を同じモデルで検証します。応答の未知の項目は無視します。

### 第 1 段（採点）

送るデータ（記事ごと。URL は送らない）:

```json
{ "id": "a1", "title": "…", "summary": "…", "feed": "ITmedia NEWS", "fixed_genre": "it-security" }
```

`fixed_genre` は固定ジャンルのフィードならジャンル ID、総合フィード（`auto`）なら `null` です。

応答（`ScoreResponse`）:

| 項目 | 型 | 内容 |
|---|---|---|
| `results[].id` | 文字列 | 入力記事の `id` |
| `results[].genre` | 文字列 | `it-security` / `lang-framework` / `economy` / `society` / `excluded` |
| `results[].importance` | 整数（1〜5） | 重要度 |
| `results[].sufficient` | 真偽値 | タイトルと本文概要だけで要約の根拠として十分か |

### 第 2 段（グループ化と要約）

送るデータ（記事ごと。URL は送らない）:

```json
{ "id": "a1", "title": "…", "summary": "…", "feed": "ITmedia NEWS", "importance": 4 }
```

あわせて、同じジャンルの通知済みの出来事（通知履歴の `title` と `summary`）を送ります。

応答（`DigestResponse`）:

| 項目 | 型 | 内容 |
|---|---|---|
| `groups[].representative_id` | 文字列 | 代表記事の `id` |
| `groups[].member_ids` | 文字列の配列 | グループに含まれる記事の `id`（代表記事を含む） |
| `groups[].title_ja` | 文字列 | 日本語の見出し |
| `groups[].summary` | 文字列 | 日本語の要約 |
| `groups[].already_notified` | 真偽値 | 通知済みの出来事と同じなら `true`（新しい事実を含む続報は `false`） |

応答の検証と扱い（入力にない ID の破棄など）は [BACKEND.md](BACKEND.md#3-gemini-api) を参照してください。

---

## 4. Discord へのペイロード

Webhook に送る JSON の形式とメッセージの分割は [FRONTEND.md](FRONTEND.md#3-メッセージの組み立て) を参照してください。

---

## 5. 実行サマリー（ログ）

実行の最後に、集計を 1 行でログ（標準エラー出力）に出します。

```
summary: feeds_total=60 feeds_ok=58 feeds_failed=2 articles_collected=320 ... candidates[it-security]=12 notified[it-security]=8 ... warnings=3 errors=0 exit_code=0
```

| 主なキー | 内容 |
|---|---|
| `feeds_total` / `feeds_ok` / `feeds_failed` | フィードの総数・取得に成功した数・失敗した数 |
| `articles_collected` | 収集ウィンドウ内の記事数 |
| `articles_without_date` / `articles_without_url` / `articles_without_title` / `articles_outside_window` | 理由ごとの除外数 |
| `history_entries` | 読み込んだ通知履歴の件数 |
| `articles_deduped` / `history_url_excluded` | URL で重複をまとめた後の件数 / 通知済み URL として除いた件数 |
| `score_passed` / `score_batches_recovered` | 第 1 段を通過した記事数 / 再送で回復したバッチ数 |
| `candidates[<genre>]` | 第 2 段に渡した候補数 |
| `digest_already_notified[<genre>]` | 通知済みの出来事として除いたグループ数 |
| `notified[<genre>]` | 投稿に成功した項目数 |
| `history_recorded` | 通知履歴に追加した件数 |
| `gemini_calls[<model>]` | モデルごとの呼び出し成功回数 |
| `warnings` / `errors` / `exit_code` | 警告数・エラー数・終了コード |
