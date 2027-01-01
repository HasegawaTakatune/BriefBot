# 設定リファレンス

`config/` 配下の 4 つの YAML ファイルの全項目と、よくある変更の手順をまとめます。
設定は `main` にコミットすると、次回の実行から反映されます（[CICD.md](CICD.md)）。

| ファイル | 内容 |
|---|---|
| [`settings.yaml`](#settingsyaml) | 実行パラメータ（収集ウィンドウ・取得・Gemini・選定条件・通知履歴） |
| [`genres.yaml`](#genresyaml) | 通知ジャンル（Discord チャンネル）の定義 |
| [`feeds.yaml`](#feedsyaml) | 収集するフィード |
| [`topics.yaml`](#topicsyaml) | 追跡する言語・フレームワークなど |

---

## 検証のルール

設定は起動時に pydantic で検証し、問題があれば **収集を始める前に** 終了コード 2（設定エラー）で止めます。

- 問題はすべて集めてから、`ファイル名: 項目パス: 理由` の形でまとめてログに出します（例: `feeds.yaml: feeds.3.url: ...`）
- **未知の項目は拒否** します。項目名の打ち間違いはエラーになります
- 省略できる項目は、省略すると下表の既定値を使います
- ID・名前の重複（ジャンルの `id`、フィードの `name`、追跡対象の `name`）はエラーです
- `feeds.yaml` で `genres.yaml` に定義されていないジャンルを指定するとエラーです
- 追跡対象（`topics.yaml`）が 1 件以上あるのに、`genres.yaml` に `lang-framework` がないとエラーです

ローカルでは、Gemini API を使わずに設定だけを検証できます（[DOCKER.md の「設定ファイルの検証」](DOCKER.md#設定ファイルconfigyamlの検証)）。

---

## settings.yaml

すべての項目を省略できます。省略した項目は既定値を使います。

### 全体

| 項目 | 型 | 既定値 | 制約 | 内容 |
|---|---|---|---|---|
| `timezone` | 文字列 | `Asia/Tokyo` | IANA のタイムゾーン名 | 見出しの日時の表示に使う |
| `window_hours` | 整数 | `12` | 1 以上 | 直近 N 時間に公開された記事を収集する。CLI の `--window-hours` で上書きできる |
| `summary_max_chars` | 整数 | `200` | 1 以上 | 要約の最大文字数。超えた分は `…` で切り詰める |

### `fetch`（フィードの取得）

| 項目 | 型 | 既定値 | 制約 | 内容 |
|---|---|---|---|---|
| `timeout_seconds` | 数値 | `15` | 0 より大きい | フィード 1 件あたりのタイムアウト（秒） |
| `concurrency` | 整数 | `10` | 1 以上 | 同時接続数 |

### `gemini`（Gemini API）

| 項目 | 型 | 既定値 | 制約 | 内容 |
|---|---|---|---|---|
| `model` | 文字列 | `gemini-4-hydrogen` | 空でない | 主モデル |
| `fallback_models` | 文字列のリスト | `[gemini-3.8-flash, gemini-3.6-flash, gemini-3.5-flash-lite]` | 各要素は空でない | 主モデルが混雑・障害・1 日の上限で使えないときに、上から順に試すモデル。`[]` で無効 |
| `retries_before_fallback` | 整数 | `1` | 0 以上 | 次のモデルがあるとき、切り替える前にそのモデルで再試行する回数 |
| `temperature` | 数値 | なし（送らない） | 0〜2 | 指定した場合だけ送る。Gemini 3.6 以降のモデルでは非推奨（無視される） |
| `batch_size` | 整数 | `25` | 1 以上 | 第 1 段（採点）で 1 回に送る記事数。大きいと応答がタイムアウトしやすく、小さいと呼び出し回数（無料枠）が増える |
| `min_interval_seconds` | 数値 | `6` | 0 以上 | 呼び出しの最小間隔（秒）。無料枠の RPM 対策 |
| `max_retries` | 整数 | `2` | 0 以上 | 一時的エラーの再試行回数（最後のモデルで使う） |
| `retry_initial_wait_seconds` | 数値 | `15` | 0 より大きい | 最初の再試行までの待機時間（秒）。以降は 2 倍ずつ（上限 60 秒） |
| `request_timeout_seconds` | 数値 | `120` | 0 より大きい | 1 回の呼び出しのタイムアウト（秒） |
| `time_budget_seconds` | 数値 | `900` | 0 より大きい | 1 回の実行で Gemini に使える合計時間（秒）。ジョブの上限（20 分）より短くする |
| `rescore_failed_batches` | 真偽値 | `true` | — | 採点に失敗したバッチを、全バッチの後に 1 回だけ再送する |
| `rescore_wait_seconds` | 数値 | `30` | 0 以上 | 再送前の待機時間（秒）。`time_budget_seconds` に含まれる |

各設定の効き方は [BACKEND.md の「Gemini API」](BACKEND.md#3-gemini-api) を参照してください。

### `selection`（通知対象の選定。全ジャンル共通の既定値）

| 項目 | 型 | 既定値 | 制約 | 内容 |
|---|---|---|---|---|
| `threshold` | 整数 | `4` | 1〜5 | この重要度以上の記事を通知対象にする |
| `max_items` | 整数 | `10` | 1 以上 | 1 回の実行で 1 ジャンルあたりに通知する最大件数 |

ジャンル別の値は `genres.yaml` の `selection` で上書きできます。

### `community_feeds`

| 項目 | 型 | 既定値 | 内容 |
|---|---|---|---|
| `enabled` | 真偽値 | `false` | `true` にすると、`topics.yaml` の `zenn` / `qiita` からフィードを追加する |

### `history`（通知履歴）

| 項目 | 型 | 既定値 | 制約 | 内容 |
|---|---|---|---|---|
| `path` | 文字列 | `.briefbot/history.json` | 空でない | 履歴ファイルのパス（実行時のカレントディレクトリからの相対パス）。変える場合は `news-digest.yml` のキャッシュの `path` も合わせる |
| `retention_hours` | 整数 | `24` | 1 以上 | この時間内に通知した記事・同じ出来事は再通知しない |

---

## genres.yaml

```yaml
genres:
  - id: it-security
    name: IT・ITエンジニア・脆弱性
    description: IT 業界・エンジニアリング・クラウド・AI・セキュリティ・脆弱性情報
    webhook_env: DISCORD_WEBHOOK_IT_SECURITY
    selection:          # 任意
      threshold: 3
```

| 項目 | 型 | 必須 | 制約 | 内容 |
|---|---|---|---|---|
| `id` | 文字列 | 必須 | `it-security` / `lang-framework` / `economy` / `society` のいずれか | ジャンル ID |
| `name` | 文字列 | 必須 | 空でない | 表示名（ドライランの出力と Gemini のプロンプトに使う） |
| `description` | 文字列 | 必須 | 空でない | ジャンルの説明。Gemini がジャンルを判定する手がかりになる |
| `webhook_env` | 文字列 | 必須 | 英大文字で始まり、英大文字・数字・`_` のみ | Webhook URL を受け取る環境変数名（GitHub Secret 名） |
| `selection.threshold` | 整数 | 任意 | 1〜5 | このジャンルだけ閾値を上書きする |
| `selection.max_items` | 整数 | 任意 | 1 以上 | このジャンルだけ最大件数を上書きする |

- `description` を変えると Gemini のジャンル判定が変わります。総合フィード（`auto`）の振り分けに影響します
- ジャンル ID はコード（`models.py` の `GenreId` と Gemini の応答スキーマ）で固定されています。**ジャンルを増やす・ID を変えるにはコードの変更が必要** です（新機能としてスペックから進める）
- 環境変数名を変えた場合は、`news-digest.yml` の `env` と GitHub Secrets も合わせて変えます

---

## feeds.yaml

```yaml
feeds:
  - { name: ITmedia NEWS, url: "https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml", genre: it-security }
  - { name: Hacker News, url: "https://hnrss.org/frontpage?points=200", genre: auto }
  - { name: 一時停止中の例, url: "https://example.com/feed", genre: economy, enabled: false }
```

| 項目 | 型 | 必須 | 制約 | 内容 |
|---|---|---|---|---|
| `name` | 文字列 | 必須 | 空でない・重複不可 | フィード名。Discord の Embed のフッター（配信元）に表示される |
| `url` | URL | 必須 | http / https | RSS 2.0 / Atom / RDF（RSS 1.0）のフィード URL |
| `genre` | 文字列 | 必須 | ジャンル ID または `auto` | 固定ジャンル、または `auto`（総合フィード。Gemini がジャンルを判定する） |
| `enabled` | 真偽値 | 任意 | 既定 `true` | `false` で一時的に収集を止める |

### フィードを追加する

1. フィードの URL がブラウザで XML として開けること、記事に公開日時（`pubDate` / `published` / `updated` など）とリンクがあることを確認する（ないと記事を拾えない）
2. 1 つのジャンルの記事しか載らないフィードは固定ジャンル、複数のジャンルが混ざるフィードは `auto` にする
3. `feeds.yaml` の該当ジャンルの節に 1 行追加する
4. ローカルで設定を検証する（[DOCKER.md](DOCKER.md#設定ファイルconfigyamlの検証)）
5. ブランチをプッシュし、GitHub Actions の `news-digest` をそのブランチで手動実行（`dry_run` にチェック）して、記事が拾われることを確認してから PR を作る

- 同じ URL が `feeds.yaml` と `topics.yaml` の両方から生まれた場合は 1 つにまとめます（`auto` より固定ジャンルを優先）
- 取得に失敗したフィードは警告してスキップするだけで、実行は止まりません
- エンタメ・芸能のニュースは収集しない方針です（[product.md](../.kiro/steering/product.md)）

---

## topics.yaml

追跡する言語・フレームワーク・ゲームエンジン・OS などです。ここから生まれるフィードのジャンルは `lang-framework` に固定されます。

```yaml
topics:
  - name: Go
    keywords: [Go, Golang]
    feeds: ["https://go.dev/blog/feed.atom"]
    github: golang/go
    zenn: go
    qiita: go
```

| 項目 | 型 | 必須 | 制約 | 内容 |
|---|---|---|---|---|
| `name` | 文字列 | 必須 | 空でない・重複不可 | 表示名。Gemini のプロンプトに追跡対象として渡す |
| `keywords` | 文字列のリスト | 任意 | 各要素は空でない | 関連キーワード。Gemini が追跡対象の記事を判定する手がかり |
| `feeds` | URL のリスト | 任意 | http / https | 公式ブログなどのフィード。フィード名は `<name> (<ホスト名>)` になる |
| `github` | 文字列 | 任意 | `owner/repo` 形式 | `https://github.com/<owner>/<repo>/releases.atom` を自動で追加する |
| `zenn` | 文字列 | 任意 | 英数字で始まり、英数字と `._+-` のみ | `https://zenn.dev/topics/<zenn>/feed` を追加する（`community_feeds.enabled: true` のときだけ） |
| `qiita` | 文字列 | 任意 | 同上 | `https://qiita.com/tags/<qiita>/feed` を追加する（`community_feeds.enabled: true` のときだけ） |
| `enabled` | 真偽値 | 任意 | 既定 `true` | `false` で一時停止（プロンプトからも外れる） |

- `feeds` も `github` もない追跡対象は、フィードは増えませんが、Gemini の採点で「追跡対象の記事を重要と判定する」手がかりとして使われます
- 追跡対象以外でも、注目度の高い新しい言語・フレームワークの話題は Gemini が重要と判定することがあります

---

## よくある変更

| やりたいこと | 変更する場所 |
|---|---|
| 通知が多すぎる / 少なすぎる | `settings.yaml` の `selection.threshold` / `max_items`、またはジャンル別に `genres.yaml` の `selection` |
| 特定のジャンルだけ件数を変える | `genres.yaml` の該当ジャンルに `selection.max_items` を追加 |
| フィードを追加・停止する | `feeds.yaml`（停止は `enabled: false`） |
| 追跡する技術を追加・停止する | `topics.yaml`（停止は `enabled: false`） |
| Zenn / Qiita も収集する | `settings.yaml` の `community_feeds.enabled: true` |
| 要約を長く / 短くする | `settings.yaml` の `summary_max_chars`（Embed の説明の上限 4096 文字以内） |
| Gemini のモデルを変える | `settings.yaml` の `gemini.model` / `fallback_models` |
| 実行時刻を変える | 設定ファイルではなく `.github/workflows/news-digest.yml` の `cron`（UTC で指定） |

エラーや警告が続くときの対処は [SETUP.md の「失敗したとき」](SETUP.md#失敗したとき) を参照してください。
