# Design Document

## Overview
news-digest は GitHub Actions 上で 1 日 2 回起動するバッチ処理である。
実行間で引き継ぐ状態は **直近 24 時間の通知履歴**（`history.json`）のみで、それ以外の状態は持たない。
通知履歴は GitHub Actions のキャッシュで実行間に受け渡し、失われても処理は継続できる（R4.3, R4.6）。

1. **Load** — `config/*.yaml` を読み込み・検証し、追跡対象から自動フィードを展開する。通知履歴を読み込み、24 時間を過ぎた項目を捨てる
2. **Collect** — 全フィードを並行取得・解析し、収集ウィンドウ（直近 12 時間）内の記事を抽出する
3. **Dedup** — 正規化 URL で重複を除去し、さらに直近 24 時間に通知済みの URL の記事を除外する（R4.1, R4.4）
4. **Score**（Gemini 第 1 段）— バッチ単位でジャンル判定・重要度・根拠十分性を判定する
5. **Select** — ジャンルごとに閾値以上の記事を候補として絞り込む
6. **Digest**（Gemini 第 2 段）— ジャンルごとに同一出来事のグループ化・代表記事選定・要約を行い、直近 24 時間に同ジャンルで通知済みの出来事と同じグループを除外する（R4.5）
7. **Notify** — ジャンルごとの Discord Webhook へ Embed で投稿する（ドライラン時は標準出力）。投稿に成功した記事を通知履歴に追加する（R4.7）
8. **Save** — 通知履歴を保存する（ドライラン時は保存しない。R4.8）
9. **Report** — 集計ログを出力し、エラー有無に応じた終了コードで終了する

収集ウィンドウは実行時刻を終点とするため、GitHub Actions の cron が遅延すると前回のウィンドウと重なることがある。
重なった範囲の記事は通知履歴の URL 照合で除外されるため、二重には通知されない。

Gemini を 2 段階に分けるのは、(a) 第 1 段で件数を大きく絞り込むことで第 2 段（要約）の入力を小さくし、
(b) 同一出来事の判定をバッチ境界をまたいでジャンル単位で行えるようにするためである。
1 回の実行の呼び出し回数は `ceil(記事数 / バッチサイズ) + ジャンル数(最大4)` 程度に収まる。

## Architecture

```mermaid
flowchart LR
  subgraph GA[GitHub Actions: cron JST 5:37 / 17:37]
    MAIN[__main__ / CLI]
  end
  CFG[(config/*.yaml)] --> LOAD[config.loader]
  HIST[(history.json\nActions cache)] <--> HS[history]
  PIPE --> HS
  MAIN --> PIPE[pipeline.run]
  PIPE --> LOAD
  PIPE --> COL[collector]
  COL -->|httpx| RSS[(RSS / Atom / RDF)]
  PIPE --> DED[dedup]
  PIPE --> SCO[analyzer.score]
  PIPE --> SEL[selector]
  PIPE --> DIG[analyzer.digest]
  SCO -->|batch| GEM[(Gemini API)]
  DIG -->|per genre| GEM
  PIPE --> NOT[notifier]
  NOT -->|Webhook| DIS[(Discord 4 channels)]
  NOT -.dry-run.-> OUT[stdout]
  PIPE --> REP[RunReport / exit code]
```

```mermaid
sequenceDiagram
  participant P as pipeline
  participant C as collector
  participant A as analyzer
  participant G as Gemini
  participant N as notifier
  P->>P: load history (drop > 24h)
  P->>C: collect(feeds, window)
  C-->>P: articles[]
  P->>P: dedup by normalized URL + drop notified URLs
  loop 各バッチ (≤ batch_size 件)
    P->>A: score(batch)
    A->>G: interactions.create(JSON schema)
    G-->>A: [{id, genre, importance, sufficient}]
  end
  P->>P: select (importance ≥ threshold)
  loop 各ジャンル
    P->>A: digest(genre, candidates, notified_24h)
    A->>G: interactions.create(JSON schema)
    G-->>A: [{representative_id, member_ids, summary, already_notified}]
  end
  P->>N: notify(genre, digests)
  N-->>P: result
  P->>P: record posted items, save history
```

## Components and Interfaces

### ディレクトリ構成
```
config/
├── settings.yaml       # 収集ウィンドウ・Gemini・選定条件などの実行パラメータ
├── genres.yaml         # 4 ジャンルの定義と Webhook 環境変数名
├── feeds.yaml          # 固定ジャンルフィード / 総合フィード
└── topics.yaml         # 追跡対象の言語・フレームワーク
src/briefbot/
├── __main__.py         # CLI エントリーポイント
├── pipeline.py         # 全体のオーケストレーション
├── config.py           # 設定の読み込み・検証・自動フィード展開
├── models.py           # ドメインモデル（pydantic）
├── collector.py        # フィード取得・解析・ウィンドウ抽出
├── urlnorm.py          # URL 正規化・重複排除
├── history.py          # 通知履歴（直近 24 時間）の読み込み・照合・保存
├── analyzer.py         # Gemini 第1段(score)・第2段(digest)・応答検証
├── llm.py              # LlmClient プロトコルと Gemini 実装
├── selector.py         # 閾値・上限による選定
├── notifier.py         # Discord Webhook 投稿 / ドライラン出力
├── retry.py            # 再試行ポリシー（tenacity ラッパー）
└── report.py           # RunReport（集計・エラー記録・終了コード）
.github/workflows/news-digest.yml
```

### `__main__.py`（CLI）
```
python -m briefbot [--dry-run] [--config-dir config] [--window-hours N] [--log-level INFO]
```
- `.env` があれば読み込む（ローカル用。`python-dotenv`）
- `pipeline.run()` の戻り値 `RunReport.exit_code` で終了する

### `config.py`
```python
def load_config(config_dir: Path) -> AppConfig: ...
def expand_feeds(config: AppConfig) -> list[FeedSource]: ...
```
- YAML → pydantic モデルで検証。失敗時は `ConfigError`（ファイル名・項目パス・理由を含む）を送出（R2.6）
- 検証内容: 必須項目、ジャンル ID の存在、URL 形式、`owner/repo` 形式、名前の重複
- `expand_feeds` は有効なフィードと、有効な追跡対象から以下を生成する（R2.4, R2.8）
  - `topic.feeds[]` → ジャンル `lang-framework` 固定のフィード
  - `topic.github` → `https://github.com/{owner}/{repo}/releases.atom`
  - `settings.community_feeds.enabled: true` の場合のみ `topic.zenn` / `topic.qiita` → Zenn / Qiita フィード
  - 同一 URL のフィードは 1 つにまとめる

### `collector.py`
```python
async def collect(feeds: list[FeedSource], window: TimeWindow, report: RunReport) -> list[Article]: ...
```
- `httpx.AsyncClient` で並行取得（同時接続数 10、タイムアウト 15 秒、User-Agent `BriefBot/0.1 (RSS reader)`）（R3.8）
- `feedparser.parse(bytes)` で RSS / Atom / RDF を解析（R3.1）
- 公開日時は `published_parsed` → `updated_parsed` の順で採用。どちらもなければ除外（R3.4）
- `window.start < published <= window.end` の記事のみ採用（R3.3）
- 本文概要は HTML タグを除去し、最大 800 文字に切り詰める
- フィード単位の失敗は `report.warn()` して継続。全フィード失敗時は `CollectError`（R3.6, R3.7）

### `urlnorm.py`
```python
def normalize_url(url: str) -> str: ...
def dedup_by_url(articles: list[Article]) -> list[Article]: ...
```
- scheme / host の小文字化、フラグメント除去、`utm_*` `fbclid` `gclid` 等の除去、クエリのソート、末尾スラッシュ除去（R4.2）
- 重複時は固定ジャンルフィード由来の記事を優先して残す（ジャンル判定の確実性のため）（R4.1）

### `history.py`
```python
class HistoryEntry(BaseModel):
    genre: GenreId
    normalized_url: str          # 代表記事とグループ所属記事の正規化 URL ごとに 1 件
    title: str                   # 通知した見出し
    summary: str                 # 通知した要約
    notified_at: AwareDatetime

class NotificationHistory:
    @classmethod
    def load(cls, path: Path, now: datetime, retention_hours: int, report: RunReport) -> "NotificationHistory": ...
    def is_notified(self, normalized_url: str) -> bool: ...
    def recent_digests(self, genre: GenreId) -> list[NotifiedDigest]: ...   # 第 2 段の照合用

class NotifiedDigest(BaseModel):   # 通知済みの出来事（同じ通知の URL 違いは 1 件にまとめる）
    title: str
    summary: str
    def record(self, items: list[DigestItem], notified_at: datetime) -> None: ...
    def save(self, path: Path) -> None: ...
```
- 保存形式は JSON（`{"version": 1, "entries": [...]}`）。読み込み時に `notified_at` が `now - retention_hours` 以前の項目を捨てる（R4.3）
- ファイルがない場合は空の履歴（初回実行・キャッシュ消失）。壊れている・形式が違う場合は `report.warn()` して空の履歴とする（R4.6）
- `record` は投稿に成功したジャンルの `DigestItem` だけを渡す（R4.7）。代表記事とグループに含まれた全記事の正規化 URL を記録する
- 保存は一時ファイルに書いてから置き換える（途中で失敗しても壊れたファイルを残さない）

### `llm.py`
```python
class LlmClient(Protocol):
    def generate_json[M: BaseModel](self, prompt: str, schema: type[M]) -> M: ...

class GeminiClient(LlmClient): ...   # google-genai の Interactions API
```
- **Interactions API**（`client.interactions.create`）で呼び出す。`generateContent` は公式に legacy とされているため使わない
  - `response_format={"type": "text", "mime_type": "application/json", "schema": <pydantic の JSON スキーマ>}` で構造化出力を指定し、`output_text` を pydantic で検証する（R5.9）
  - `store=false` を指定し、入出力を Gemini 側に保存しない（無料枠の既定は 1 日保存）
- モデル名は `settings.yaml` から（R5.11）。`temperature` は任意で、指定時のみ `generation_config` で送る（Gemini 3.6 以降では非推奨・無視される）
- テストではフェイク実装に差し替える
- 一時的エラー（429 / 5xx / タイムアウト）は `retry.py` の指数バックオフ（最大 2 回、`retry_initial_wait_seconds` の 15 秒 → 30 秒）で再試行（R9.1）。フォールバック先がある場合の回数は下記「モデルのフォールバック」に従う
- 1 日あたりの利用上限（RPD）による 429 は当日中に回復しないため再試行せず、その実行の以降の呼び出しでそのモデルを使わない。フォールバック先がなければ失敗（`LlmQuotaExhausted`）とする。判定はメッセージの「per day」、または QuotaFailure の quotaId（`PerDay` を含む）
- 1 回の呼び出しは `request_timeout_seconds`（初期値 120 秒）で打ち切る（SDK の既定は応答を無期限に待つため）
- 最初の呼び出しから `time_budget_seconds`（初期値 900 秒）を過ぎたら、以降の呼び出し・再試行は行わず失敗（`LlmTimeBudgetExceeded`）とし、ジョブのタイムアウト（20 分）を防ぐ。待機後に時間が残らない再試行も行わない
- 呼び出し間に `min_interval_seconds`（初期値 6 秒）の待機を入れ、RPM 制限を超えないようにする（R5.2）

**モデルのフォールバック**（R5.11, R9.6〜R9.11）
- 呼び出すモデルは `[model, *fallback_models]` の順の一覧（モデルチェーン）とする。`fallback_models` が空なら従来どおり 1 モデルで動作する
- 1 回の `generate_json` は、チェーンのうち「この実行でまだ失敗と判定していない最初のモデル」から呼び出す
- モデルごとの失敗判定と切り替え:

  | 失敗の種類 | そのモデルでの再試行 | その後 |
  |---|---|---|
  | 5xx（503 high demand を含む）/ タイムアウト / 分単位の 429 | 次のモデルがあれば `retries_before_fallback` 回（初期値 1）、最後のモデルなら `max_retries` 回 | 失敗と判定して次のモデルへ（R9.6） |
  | 1 日の利用上限（429 RPD） | しない | 失敗と判定して次のモデルへ（R9.7） |
  | 429 以外の 4xx（リクエスト不正・モデル名の誤りなど） | しない | フォールバックせず `LlmError`（R9.9） |
  | 応答のスキーマ不適合 / 未完了 | しない | フォールバックせず `LlmResponseError`（R9.9） |

  - 503 の混雑はモデル単位で起きるため、混雑中のモデルで長く待つより早めに別モデルへ切り替える。再試行も 1 日の回数枠を消費する点も考慮する
  - 無料枠の 1 日の上限はモデルごとに別枠のため、RPD に達したモデルからの切り替えでも処理を続けられる
- 失敗と判定したモデルは、その実行の以降の呼び出しでも使わない（R9.8）。混雑中のモデルに毎バッチ再試行して時間と回数枠を使わないため。実行は 12 時間ごとなので、次の実行では再び主モデルから試す
- 最後に残ったモデルの一時的エラーは失敗と判定せず（切り替え先がないため従来と同じ扱い）、そのバッチ / ジャンルだけを失敗とし、次の呼び出しでは再びそのモデルを試す
- すべてのモデルが失敗と判定済みなら API を呼ばずに失敗とする（R9.10）。すべてが RPD 起因なら `LlmQuotaExhausted`、それ以外を含むなら `LlmError`。メッセージには試したモデルと各失敗理由を含める
- `time_budget_seconds`・`min_interval_seconds`・`request_timeout_seconds` はモデル間で共有する（切り替えても合計時間・呼び出し間隔は変わらない）。`temperature` も全モデル共通
- モデルを切り替えたときは WARNING ログを出す（例: `gemini-4-hydrogen が失敗したため <次のモデル> に切り替えます: HTTP 503 ...`）
- `GeminiClient.calls_by_model: dict[str, int]` に、モデルごとの呼び出し成功回数を記録する。`pipeline` は分析後にこれを `RunReport` のサマリーへ `gemini_calls[<model>]=n` として出し、主モデル以外が 1 回以上使われていれば `report.warn()` する（R9.11。警告なので終了コードには影響しない）

### `analyzer.py`
```python
def score(articles: list[Article], ctx: AnalysisContext, llm: LlmClient, report: RunReport) -> list[ScoredArticle]: ...
def digest(genre: Genre, candidates: list[ScoredArticle], ctx: AnalysisContext, llm: LlmClient, report: RunReport) -> list[DigestItem]: ...
```

**第 1 段 score**（バッチサイズ初期値 25 件。大きくすると 1 回の応答が `request_timeout_seconds` を超えやすい）（R5.1, R5.3〜R5.6, R5.10, R6.4）
- バッチ分け: バッチ数は `ceil(記事数 / batch_size)` とし、記事をフィードごとにまとめてから各バッチへ 1 件ずつ順に配る。
  収集順（フィード順 = ジャンル順）のまま区切ると、1 バッチの失敗で特定ジャンルの記事がまとめて失われるため。結果は入力の順に戻して返す
- 入力: 各記事を短い ID（`a1`, `a2` …）・タイトル・本文概要・フィード名・固定ジャンル（あれば）で表現。**URL は渡さない**
- プロンプトに含める情報: 4 ジャンルの定義、追跡対象の名前とキーワード一覧、重要度基準、除外基準（エンタメ・芸能）
- 出力スキーマ: `[{id, genre: "it-security"|"lang-framework"|"economy"|"society"|"excluded", importance: 1-5, sufficient: bool}]`
- 後処理:
  - 入力に存在しない `id` は破棄（R6.3）
  - 固定ジャンルフィードの記事は、Gemini が `excluded` と判定した場合を除き設定ジャンルを採用（R5.4）
  - `sufficient=false` または `excluded` は除外（R5.10, R6.4）
  - 応答が取得できない / スキーマ不適合のバッチは、すぐには除外せず「再送待ち」にして `report.warn()` する（R9.12）
- 失敗したバッチの再送（R9.12）:
  - 全バッチを 1 回ずつ送った後、再送待ちのバッチがあれば `gemini.rescore_wait_seconds`（初期値 30 秒）待ってから、
    各バッチを 1 回だけ再送する（バッチの中身は変えない）。混雑（503）は一時的なことが多いため
  - 再送しない失敗: `LlmQuotaExhausted`（全モデルが 1 日の上限）と `LlmTimeBudgetExceeded`（合計時間超過）。
    再送しても API に届かないため、最初の失敗の時点で `report.error()` する
  - 再送で使うモデルは R9.8 に従う（その実行で失敗と判定したモデルは使わない）。待機も Gemini 呼び出しの合計時間
    （`time_budget_seconds`）に含まれ、残りがなければ `LlmTimeBudgetExceeded` で失敗する
  - 再送に成功したバッチは結果を採用し `report.warn()`（終了コードに影響しない）、件数を `score_batches_recovered` に集計する
  - 再送も失敗したバッチは全件を除外し `report.error()`（R5.9, R9.2）
  - `gemini.rescore_failed_batches: false` で再送しない（失敗したバッチは従来どおりすぐ除外して `report.error()`）
  - テスト用に `score()` は待機関数 `sleep`（既定 `time.sleep`）を受け取る
- 処理できなかった記事があるジャンルの記録（R8.9）:
  - 最終的に失敗したバッチに含まれる固定ジャンルフィードの記事のジャンルと、総合フィード（`auto`）の記事が含まれていれば
    全ジャンルを `report.mark_incomplete(genre)` で記録する

**第 2 段 digest**（ジャンルごとに 1 回）（R4.5, R5.7, R5.8, R6.1）
```python
def digest(genre: Genre, candidates: list[ScoredArticle], ctx: AnalysisContext, llm: LlmClient,
           report: RunReport, notified: list[NotifiedDigest] = ()) -> list[DigestItem]: ...
```
- 入力: 選定候補の ID・タイトル・本文概要・フィード名・重要度、および直近 24 時間に同ジャンルで通知済みの見出し・要約（`notified`、URL は渡さない）
- 指示: 入力の情報のみに基づき要約すること、推測や外部知識で補わないこと、日本語 200 文字以内、英語記事も日本語で要約すること。
  各グループが通知済みの出来事と同じかを判定すること（通知済みの内容に新しい事実が加わった続報は「同じ」とみなさず、通知する）
- 出力スキーマ: `[{representative_id, member_ids: [id], title_ja, summary, already_notified: bool}]`
- 後処理:
  - `already_notified=true` のグループは除外し、件数を集計する（R4.5）
  - `representative_id` / `member_ids` が入力に存在しない項目は破棄（R6.3）
  - 1 つの記事 ID が複数グループに現れた場合は最初のグループのみ採用
  - `summary` が空なら破棄。200 文字を超える場合は切り詰める
  - **URL・配信元・公開日時は Gemini の出力ではなく、代表記事の元データから付与する**（R6.2, R6.5）
- 失敗時はそのジャンルを通知せず `report.error()`（R9.2）し、`report.mark_incomplete(genre.id)` で記録する（R8.9）

### `selector.py`
```python
def select_candidates(scored: list[ScoredArticle], rules: dict[GenreId, SelectionRule]) -> dict[GenreId, list[ScoredArticle]]: ...
def limit_digests(items: list[DigestItem], rule: SelectionRule) -> list[DigestItem]: ...
```
- 候補: `importance >= threshold`（初期値 4）（R7.1）。第 2 段の入力が過大にならないよう候補は上限 `max_items × 3` 件まで
- 最終: 代表記事の重要度降順 → 公開日時降順で `max_items`（初期値 10）件まで（R7.2）
- `threshold` / `max_items` はジャンルごとに上書き可能（R7.3）

### `notifier.py`
```python
class Notifier(Protocol):
    async def send(self, genre: Genre, items: list[DigestItem], run_at: datetime,
                   *, incomplete: bool = False) -> bool: ...
    # 全メッセージの投稿に成功したら True（通知履歴への記録に使う。R4.7）
    # incomplete=True なら見出しに「処理できなかった記事がある」旨を付ける（R8.9）

class DiscordWebhookNotifier(Notifier): ...
class DryRunNotifier(Notifier): ...   # 標準出力に整形表示（R1.4）
```
- Webhook URL は `os.environ[genre.webhook_env]`。未設定ならスキップして警告（R8.2, R8.7）
- 投稿内容（R8.3）:
  - `content`: `📰 2026-12-13 06:00 のニュース（N 件）`
  - `embeds[]`: `title`=記事タイトル（日本語化したもの、256 文字以内）、`url`=元記事、`description`=要約、
    `footer`=配信元、`fields`=重要度（★表示）、`timestamp`=公開日時、`color`=重要度に応じた色
- 1 メッセージあたり Embed 10 件・合計 6000 文字以内に分割（R8.4）
- HTTP 429 は応答の `retry_after` 秒待って再送、5xx は指数バックオフ（最大 3 回）（R8.5）
- 再試行後も失敗したジャンルは `report.error()` して他ジャンルを継続（R8.6）
- 対象記事 0 件のジャンルには見出し（0 件）だけを投稿する（停止と区別するため。R8.8）
- Gemini 分析の失敗で記事を処理できなかった可能性があるジャンル（`incomplete=True`）は、件数にかかわらず見出しの末尾に
  ` ⚠️ システムエラーのため一部の記事を取得できませんでした` を付ける（R8.9）。
  例: `📰 2026-12-13 06:00 のニュース（0 件） ⚠️ システムエラーのため一部の記事を取得できませんでした`
  内部構成（利用している外部サービス名など）を推測されないよう、注記では原因をぼかす。詳細は実行ログに残す
- `pipeline` は `genre.id in report.incomplete_genres` を `incomplete` に渡す。`DryRunNotifier` も同じ見出しを表示する

### `report.py`
```python
class RunReport:
    def warn(self, stage: str, message: str) -> None: ...
    def error(self, stage: str, message: str) -> None: ...
    def mark_incomplete(self, genre: GenreId) -> None: ...   # 処理できなかった記事があるジャンルを記録（R8.9）
    incomplete_genres: set[GenreId]
    def count(self, key: str, value: int, genre: GenreId | None = None) -> None: ...
    @property
    def exit_code(self) -> int: ...   # 0: 正常 / 1: エラーあり / 2: 設定エラー
```
- 最後にサマリーを出力: フィード数（成功/失敗）、収集件数、重複排除後件数、通知履歴による除外件数（URL 一致・同一出来事）、第 1 段通過件数、ジャンル別通知件数、警告・エラー件数（R9.4）
- ログ出力時に Webhook URL・API キーをマスクするフィルタを logging に設定（R9.5）

### `.github/workflows/news-digest.yml`
```yaml
on:
  schedule:
    - cron: "37 20 * * *"  # JST 5:37
    - cron: "37 8 * * *"   # JST 17:37
  workflow_dispatch:
    inputs:
      dry_run: { type: boolean, default: false }
concurrency: { group: news-digest, cancel-in-progress: false }
jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout
      - uses: astral-sh/setup-uv
      - run: uv sync --frozen
      # 通知履歴を前回の実行から復元する（キャッシュは不変なので実行ごとに別のキーで保存する）
      - uses: actions/cache/restore
        with:
          path: .briefbot/history.json
          key: briefbot-history-${{ github.run_id }}-${{ github.run_attempt }}   # Re-run 時もキーが重複しないよう run_attempt を含める
          restore-keys: briefbot-history-
      - run: uv run python -m briefbot ${{ inputs.dry_run && '--dry-run' || '' }}
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          DISCORD_WEBHOOK_IT_SECURITY: ${{ secrets.DISCORD_WEBHOOK_IT_SECURITY }}
          DISCORD_WEBHOOK_LANG_FRAMEWORK: ${{ secrets.DISCORD_WEBHOOK_LANG_FRAMEWORK }}
          DISCORD_WEBHOOK_ECONOMY: ${{ secrets.DISCORD_WEBHOOK_ECONOMY }}
          DISCORD_WEBHOOK_SOCIETY: ${{ secrets.DISCORD_WEBHOOK_SOCIETY }}
      # 一部のジャンルが失敗（終了コード 1）しても、投稿済みの記事の履歴は保存する
      - uses: actions/cache/save
        if: ${{ always() && !inputs.dry_run && hashFiles('.briefbot/history.json') != '' }}
        with:
          path: .briefbot/history.json
          key: briefbot-history-${{ github.run_id }}-${{ github.run_attempt }}   # Re-run 時もキーが重複しないよう run_attempt を含める
```
- キャッシュは 7 日間アクセスがないと削除されるが、1 日 2 回の実行で毎回参照されるため実運用では残る。削除された場合は R4.6 により履歴なしで動作する
（アクションのバージョンは実装時に最新安定版へ固定する）

## Data Models

### 設定ファイル

**`config/settings.yaml`**
```yaml
timezone: Asia/Tokyo
window_hours: 12
fetch:
  timeout_seconds: 15
  concurrency: 10
gemini:
  model: gemini-4-hydrogen       # 無料枠で利用可能・新規プロジェクト向けの公式推奨モデル（2026-12 確認）
  fallback_models:               # 主モデルの失敗時に順に試すモデル（R5.11, R9.6〜R9.8）。空なら切り替えない
    - gemini-3.8-flash           # 主モデルから 1 段階ずつ下げる（いずれも無料枠・stable。2026-12 確認）
    - gemini-3.6-flash
    - gemini-3.5-flash-lite
  retries_before_fallback: 1     # 次のモデルがあるとき、切り替え前にそのモデルで再試行する回数
  # temperature: 0.2             # 任意。指定時のみ送る（Gemini 3.6 以降では非推奨・無視される）
  batch_size: 25                 # 応答が request_timeout_seconds（120 秒）に収まる件数（1 件あたり約 2 秒）
  min_interval_seconds: 6
  max_retries: 2
  retry_initial_wait_seconds: 15
  request_timeout_seconds: 120
  time_budget_seconds: 900       # ジョブの上限（20 分）未満
  rescore_failed_batches: true   # 失敗した採点バッチを、全バッチの後に 1 回だけ再送する（R9.12）
  rescore_wait_seconds: 30       # 再送前の待機時間（秒）。合計時間（time_budget_seconds）に含まれる
selection:                       # 全ジャンル共通の既定値
  threshold: 4
  max_items: 10
summary_max_chars: 200
community_feeds:
  enabled: false                 # Zenn / Qiita の言語別フィード（R2.8）
history:
  path: .briefbot/history.json   # 通知履歴ファイル（Actions のキャッシュで実行間に引き継ぐ）
  retention_hours: 24            # この時間内に通知した記事・出来事は再通知しない（R4.3〜R4.5）
```

**`config/genres.yaml`**
```yaml
genres:
  - id: it-security
    name: IT・ITエンジニア・脆弱性
    description: IT 業界・エンジニアリング・クラウド・AI・セキュリティ・脆弱性情報
    webhook_env: DISCORD_WEBHOOK_IT_SECURITY
  - id: lang-framework
    name: 言語・フレームワーク
    description: プログラミング言語・フレームワーク・ランタイムのリリースや動向
    webhook_env: DISCORD_WEBHOOK_LANG_FRAMEWORK
  - id: economy
    name: 経済
    description: 経済・金融・市場・企業動向
    webhook_env: DISCORD_WEBHOOK_ECONOMY
    selection: { max_items: 8 }   # ジャンル別上書きの例（R7.3）
  - id: society
    name: 政治・国内・国際
    description: 政治・国内の社会ニュース・国際情勢
    webhook_env: DISCORD_WEBHOOK_SOCIETY
```

**`config/feeds.yaml`**（`genre: auto` は総合フィード）
```yaml
feeds:
  - { name: ITmedia NEWS, url: "https://rss.itmedia.co.jp/rss/2.0/news_bursts.xml", genre: it-security }
  - { name: JVN, url: "https://jvn.jp/rss/jvn.rdf", genre: it-security }
  - { name: InfoQ, url: "https://feed.infoq.com/", genre: auto }
  - { name: Hacker News, url: "https://hnrss.org/frontpage?points=200", genre: auto }
  - { name: NHK 経済, url: "https://www.nhk.or.jp/rss/news/cat5.xml", genre: economy }
  # ...（調査済み候補をすべて記載。enabled: false で無効化可能）
```

**`config/topics.yaml`**（追跡対象。ここを編集するだけで追加・削除できる）
```yaml
topics:
  - name: Laravel
    keywords: [Laravel, Eloquent, Livewire]
    feeds: ["https://laravel-news.com/feed"]
    github: laravel/framework
    zenn: laravel
    qiita: laravel
  - name: Nuxt
    keywords: [Nuxt, Nitro]
    feeds: ["https://nuxt.com/blog/rss.xml"]
    github: nuxt/nuxt
    zenn: nuxt
    qiita: nuxt
  # Python, TypeScript, Vue, PHP, Rust も同様
  # enabled: false で一時停止
```

### ドメインモデル（`models.py`、pydantic）
```python
GenreId = Literal["it-security", "lang-framework", "economy", "society"]

class FeedSource(BaseModel):
    name: str
    url: HttpUrl
    genre: GenreId | Literal["auto"]
    origin: Literal["feed", "topic", "github", "community"]

class Article(BaseModel):
    id: str                  # 実行内で一意な短い ID（a1, a2, ...）
    title: str
    url: str                 # 元 URL（通知に使う）
    normalized_url: str
    published_at: datetime   # tz-aware
    summary: str             # HTML 除去・切り詰め済み
    source: FeedSource

class ScoredArticle(BaseModel):
    article: Article
    genre: GenreId
    importance: int          # 1-5

class DigestItem(BaseModel):
    genre: GenreId
    title: str               # 日本語タイトル（Gemini）
    summary: str             # 日本語要約（Gemini）
    importance: int          # 代表記事の重要度（元データ）
    url: str                 # 代表記事の元 URL（元データ）
    source_name: str         # 代表記事の配信元（元データ）
    published_at: datetime   # 代表記事の公開日時（元データ）
    related_count: int       # 同一出来事としてまとめた記事数
    member_urls: list[str]   # グループに含まれる全記事の正規化 URL（代表記事を含む。元データ。通知履歴用）
```

## Error Handling

| 事象 | 振る舞い | 終了コード | 要件 |
|---|---|---|---|
| 設定ファイル不正 | 収集前に中止し、問題箇所を出力 | 2 | R2.6 |
| `GEMINI_API_KEY` 未設定（ドライラン時も Gemini は使うため必須） | 収集前に中止 | 2 | R9.3 |
| 一部フィードの取得・解析失敗 | 警告してスキップ | 0 | R3.6 |
| 全フィード失敗 | 中止 | 1 | R3.7 |
| 公開日時・URL のない記事 | 黙って除外（件数はログ） | 0 | R3.4, R3.5 |
| Gemini 一時エラー（5xx / タイムアウト / 分単位の 429） | 指数バックオフで再試行（次のモデルがあれば `retries_before_fallback` 回、最後のモデルなら `max_retries` 回）し、なお失敗したら次のモデルへ切り替え | — | R9.1, R9.6 |
| Gemini 1 日の利用上限（429 RPD） | 再試行せず次のモデルへ切り替え。以降の呼び出しでもそのモデルを使わない | — | R9.7, R9.8 |
| Gemini フォールバック先のモデルで成功 | 警告を記録し、サマリーにモデル別の呼び出し回数を出力 | 0 | R9.11 |
| Gemini 全モデルで失敗 | 該当バッチ / ジャンルを失敗扱い（以降の呼び出しも API に送らない） | 1 | R9.2, R9.10 |
| Gemini リクエスト不正（429 以外の 4xx） | フォールバックせず該当バッチ / ジャンルを失敗扱い | 1 | R9.2, R9.9 |
| Gemini 呼び出しの合計時間超過 | 以降の呼び出し・再試行を行わず、該当バッチ / ジャンルを失敗扱い | 1 | R9.2 |
| Gemini 第 1 段バッチ失敗 / スキーマ不適合（初回） | 残りのバッチの後に待機してから 1 回だけ再送（上限・時間超過による失敗は再送しない） | — | R9.12 |
| Gemini 第 1 段バッチの再送に成功 | 結果を採用し警告 | 0 | R9.12 |
| Gemini 第 1 段バッチ失敗（再送後も） | そのバッチ除外、残り継続。影響するジャンルの見出しに注記 | 1 | R5.9, R9.2, R8.9 |
| Gemini 第 2 段ジャンル失敗 | そのジャンルは見出し（0 件）と注記のみ、他は継続 | 1 | R9.2, R8.9 |
| 存在しない ID を含む応答 | 該当項目のみ破棄 | 0 | R6.3 |
| 通知履歴がない（初回・キャッシュ消失） | 空の履歴で継続 | 0 | R4.6 |
| 通知履歴が壊れている | 警告して空の履歴で継続 | 0 | R4.6 |
| 通知履歴の保存失敗 | エラー記録（次回は重複排除の精度が下がる） | 1 | R4.3 |
| Webhook URL 未設定 | そのジャンルをスキップして警告 | 0 | R8.7 |
| Discord 429 | `retry_after` 待機後に再送 | — | R8.5 |
| Discord 投稿の最終失敗 | エラー記録、他ジャンル継続 | 1 | R8.6 |
| 通知対象 0 件 | 見出し（0 件）だけ投稿 | 0 | R8.8 |

- 警告（warn）は終了コードに影響しない。エラー（error）が 1 件以上なら終了コード 1（R9.3）
- GitHub Actions は非ゼロ終了でジョブ失敗となり、リポジトリ所有者へ通知される

## Testing Strategy
- **ユニットテスト（pytest）**
  - `config`: 正常系、各種不正パターン、自動フィード展開（GitHub / コミュニティ ON・OFF / URL 重複）
  - `collector`: `tests/fixtures/` の RSS 2.0・Atom・RDF サンプル解析、ウィンドウ境界、日時欠落、HTML 除去
  - `urlnorm`: トラッキングパラメータ・末尾スラッシュ・大文字小文字・フラグメント
  - `history`: 読み込み時の 24 時間超の破棄、ファイルなし・破損時の空履歴と警告、URL 照合、ジャンル別の通知済み一覧、記録・保存の往復
  - `llm`: Interactions API へのリクエスト内容（`response_format`・`store=false`）、応答の検証、再試行、呼び出し間隔（SDK はモック）、
    モデルのフォールバック（503 が続いたら次のモデルへ / RPD は再試行せず次へ / 失敗したモデルを以降使わない / 4xx・スキーマ不適合では切り替えない / 全モデル失敗 / 合計時間の共有 / `calls_by_model`）
  - `analyzer`: `FakeLlmClient` で正常応答・存在しない ID・スキーマ不適合・固定ジャンル優先・URL を元データから付与すること・通知済みの出来事の除外
  - `selector`: 閾値・上限・ジャンル別上書き・並び順
  - `notifier`: Embed 生成、10 件 / 6000 文字での分割、429 再送、未設定スキップ（`respx` で httpx をモック）
  - `report`: 終了コード、秘密情報のマスク
- **統合テスト**: フィクスチャフィード + `FakeLlmClient` + `DryRunNotifier` でパイプライン全体を実行し、出力内容と RunReport を検証。
  通知履歴ありの 2 回連続実行で、同じ URL・同じ出来事が 2 回目に通知されないこと、ドライランでは履歴が更新されないことを検証
- **手動確認**: `workflow_dispatch` の `dry_run: true` で本番フィード・本物の Gemini を使い、Discord 投稿なしで内容を確認
- 外部 API（RSS 取得・Gemini・Discord）はテストで実際に呼ばない

## 依存ライブラリ（tech.md への追加分）
| 用途 | ライブラリ |
|---|---|
| YAML 読み込み | `pyyaml` |
| 再試行 | `tenacity` |
| `.env` 読み込み | `python-dotenv` |
| httpx モック（dev） | `respx` |
| 非同期テスト（dev） | `pytest-asyncio` |

## Requirements Traceability
| Requirement | Design element |
|---|---|
| 1.1, 1.2 | `.github/workflows/news-digest.yml`（schedule / workflow_dispatch） |
| 1.3 | `__main__.py`（`python -m briefbot`） |
| 1.4 | `--dry-run` / `DryRunNotifier` |
| 2.1–2.3 | `config/*.yaml`、`config.load_config`、`models` |
| 2.4, 2.8 | `config.expand_feeds`、`settings.community_feeds` |
| 2.5 | 設定駆動（`topics.yaml` の編集のみで反映） |
| 2.6 | `ConfigError`、終了コード 2 |
| 2.7 | 初期 `config/*.yaml`（調査済みフィード・追跡対象 7 件） |
| 3.1–3.5 | `collector.collect` |
| 3.6, 3.7 | `collector` + `RunReport.warn` / `CollectError` |
| 3.8 | `collector`（タイムアウト・User-Agent） |
| 4.1, 4.2 | `urlnorm.normalize_url` / `dedup_by_url` |
| 4.3, 4.4, 4.6–4.8 | `history.NotificationHistory`、Actions のキャッシュ（`news-digest.yml`） |
| 4.5 | `analyzer.digest`（`notified` 入力と `already_notified` 出力） |
| 5.1, 5.2 | `analyzer.score`（バッチ）、`llm`（`min_interval_seconds`・再試行） |
| 5.3–5.6, 5.10 | `analyzer.score`（プロンプト・後処理） |
| 5.7, 5.8 | `analyzer.digest` |
| 5.9 | `GeminiClient.generate_json`（Interactions API の `response_format`）+ 検証 |
| 5.11 | `settings.gemini.model` / `settings.gemini.fallback_models` |
| 6.1 | `analyzer.digest` のプロンプト |
| 6.2, 6.5 | `DigestItem` の URL 等を元データから付与 |
| 6.3 | `analyzer` の ID 検証（URL を Gemini に渡さない） |
| 6.4 | `score` の `sufficient` 判定 |
| 7.1–7.3 | `selector`、`settings.selection` / `genres[].selection` |
| 8.1–8.8 | `notifier.DiscordWebhookNotifier` |
| 8.9 | `RunReport.mark_incomplete` / `incomplete_genres`、`Notifier.send(incomplete=...)` の見出し注記 |
| 9.1, 9.2 | `retry.py`、`analyzer` の失敗時処理 |
| 9.6–9.10 | `GeminiClient` のモデルチェーン（`fallback_models`・`retries_before_fallback`） |
| 9.12 | `analyzer.score` の再送（`gemini.rescore_failed_batches` / `rescore_wait_seconds`） |
| 9.11 | `GeminiClient.calls_by_model`、`pipeline` の警告とサマリー出力 |
| 9.3 | `RunReport.exit_code` |
| 9.4, 9.5 | `RunReport` のサマリー・マスクフィルタ |
