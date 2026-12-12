# Design Document

## Overview
news-digest は GitHub Actions 上で 1 日 2 回起動する **ステートレスなバッチ処理** である。
1 回の実行は以下のパイプラインで完結し、実行間で状態（投稿履歴など）を保持しない。

1. **Load** — `config/*.yaml` を読み込み・検証し、追跡対象から自動フィードを展開する
2. **Collect** — 全フィードを並行取得・解析し、収集ウィンドウ（直近 12 時間）内の記事を抽出する
3. **Dedup** — 正規化 URL で重複を除去する
4. **Score**（Gemini 第 1 段）— バッチ単位でジャンル判定・重要度・根拠十分性を判定する
5. **Select** — ジャンルごとに閾値以上の記事を候補として絞り込む
6. **Digest**（Gemini 第 2 段）— ジャンルごとに同一出来事のグループ化・代表記事選定・要約を行う
7. **Notify** — ジャンルごとの Discord Webhook へ Embed で投稿する（ドライラン時は標準出力）
8. **Report** — 集計ログを出力し、エラー有無に応じた終了コードで終了する

Gemini を 2 段階に分けるのは、(a) 第 1 段で件数を大きく絞り込むことで第 2 段（要約）の入力を小さくし、
(b) 同一出来事の判定をバッチ境界をまたいでジャンル単位で行えるようにするためである。
1 回の実行の呼び出し回数は `ceil(記事数 / バッチサイズ) + ジャンル数(最大4)` 程度に収まる。

## Architecture

```mermaid
flowchart LR
  subgraph GA[GitHub Actions: cron JST 6:00 / 18:00]
    MAIN[__main__ / CLI]
  end
  CFG[(config/*.yaml)] --> LOAD[config.loader]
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
  P->>C: collect(feeds, window)
  C-->>P: articles[]
  P->>P: dedup by normalized URL
  loop 各バッチ (≤ batch_size 件)
    P->>A: score(batch)
    A->>G: generate_content(JSON schema)
    G-->>A: [{id, genre, importance, sufficient}]
  end
  P->>P: select (importance ≥ threshold)
  loop 各ジャンル
    P->>A: digest(genre, candidates)
    A->>G: generate_content(JSON schema)
    G-->>A: [{representative_id, member_ids, summary}]
  end
  P->>N: notify(genre, digests)
  N-->>P: result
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

### `llm.py`
```python
class LlmClient(Protocol):
    def generate_json(self, prompt: str, schema: type[BaseModel]) -> BaseModel: ...

class GeminiClient(LlmClient): ...   # google-genai。response_mime_type=application/json + response_schema
```
- モデル名・temperature は `settings.yaml` から（R5.11）。テストではフェイク実装に差し替える
- 一時的エラー（429 / 5xx / タイムアウト）は `retry.py` の指数バックオフ（最大 4 回）で再試行（R9.1）
- 呼び出し間に `min_interval_seconds`（初期値 6 秒）の待機を入れ、RPM 制限を超えないようにする（R5.2）

### `analyzer.py`
```python
def score(articles: list[Article], ctx: AnalysisContext, llm: LlmClient, report: RunReport) -> list[ScoredArticle]: ...
def digest(genre: Genre, candidates: list[ScoredArticle], ctx: AnalysisContext, llm: LlmClient, report: RunReport) -> list[DigestItem]: ...
```

**第 1 段 score**（バッチサイズ初期値 40 件）（R5.1, R5.3〜R5.6, R5.10, R6.4）
- 入力: 各記事を短い ID（`a1`, `a2` …）・タイトル・本文概要・フィード名・固定ジャンル（あれば）で表現。**URL は渡さない**
- プロンプトに含める情報: 4 ジャンルの定義、追跡対象の名前とキーワード一覧、重要度基準、除外基準（エンタメ・芸能）
- 出力スキーマ: `[{id, genre: "it-security"|"lang-framework"|"economy"|"society"|"excluded", importance: 1-5, sufficient: bool}]`
- 後処理:
  - 入力に存在しない `id` は破棄（R6.3）
  - 固定ジャンルフィードの記事は、Gemini が `excluded` と判定した場合を除き設定ジャンルを採用（R5.4）
  - `sufficient=false` または `excluded` は除外（R5.10, R6.4）
  - 応答が取得できない / スキーマ不適合のバッチは、そのバッチ全件を除外し `report.error()`（R5.9, R9.2）

**第 2 段 digest**（ジャンルごとに 1 回）（R5.7, R5.8, R6.1）
- 入力: 選定候補の ID・タイトル・本文概要・フィード名・重要度
- 指示: 入力の情報のみに基づき要約すること、推測や外部知識で補わないこと、日本語 200 文字以内、英語記事も日本語で要約すること
- 出力スキーマ: `[{representative_id, member_ids: [id], title_ja, summary}]`
- 後処理:
  - `representative_id` / `member_ids` が入力に存在しない項目は破棄（R6.3）
  - 1 つの記事 ID が複数グループに現れた場合は最初のグループのみ採用
  - `summary` が空なら破棄。200 文字を超える場合は切り詰める
  - **URL・配信元・公開日時は Gemini の出力ではなく、代表記事の元データから付与する**（R6.2, R6.5）
- 失敗時はそのジャンルを通知せず `report.error()`（R9.2）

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
    async def send(self, genre: Genre, items: list[DigestItem], run_at: datetime) -> None: ...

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
- 対象記事 0 件のジャンルは投稿しない（R8.8）

### `report.py`
```python
class RunReport:
    def warn(self, stage: str, message: str) -> None: ...
    def error(self, stage: str, message: str) -> None: ...
    def count(self, key: str, value: int, genre: GenreId | None = None) -> None: ...
    @property
    def exit_code(self) -> int: ...   # 0: 正常 / 1: エラーあり / 2: 設定エラー
```
- 最後にサマリーを出力: フィード数（成功/失敗）、収集件数、重複排除後件数、第 1 段通過件数、ジャンル別通知件数、警告・エラー件数（R9.4）
- ログ出力時に Webhook URL・API キーをマスクするフィルタを logging に設定（R9.5）

### `.github/workflows/news-digest.yml`
```yaml
on:
  schedule:
    - cron: "0 21 * * *"   # JST 6:00
    - cron: "0 9 * * *"    # JST 18:00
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
      - run: uv run python -m briefbot ${{ inputs.dry_run && '--dry-run' || '' }}
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          DISCORD_WEBHOOK_IT_SECURITY: ${{ secrets.DISCORD_WEBHOOK_IT_SECURITY }}
          DISCORD_WEBHOOK_LANG_FRAMEWORK: ${{ secrets.DISCORD_WEBHOOK_LANG_FRAMEWORK }}
          DISCORD_WEBHOOK_ECONOMY: ${{ secrets.DISCORD_WEBHOOK_ECONOMY }}
          DISCORD_WEBHOOK_SOCIETY: ${{ secrets.DISCORD_WEBHOOK_SOCIETY }}
```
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
  model: gemini-2.5-flash        # 実装時に無料枠で利用可能な最新モデルを確認して設定
  temperature: 0.2
  batch_size: 40
  min_interval_seconds: 6
  max_retries: 4
selection:                       # 全ジャンル共通の既定値
  threshold: 4
  max_items: 10
summary_max_chars: 200
community_feeds:
  enabled: false                 # Zenn / Qiita の言語別フィード（R2.8）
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
```

## Error Handling

| 事象 | 振る舞い | 終了コード | 要件 |
|---|---|---|---|
| 設定ファイル不正 | 収集前に中止し、問題箇所を出力 | 2 | R2.6 |
| `GEMINI_API_KEY` 未設定（ドライラン時も Gemini は使うため必須） | 収集前に中止 | 2 | R9.3 |
| 一部フィードの取得・解析失敗 | 警告してスキップ | 0 | R3.6 |
| 全フィード失敗 | 中止 | 1 | R3.7 |
| 公開日時・URL のない記事 | 黙って除外（件数はログ） | 0 | R3.4, R3.5 |
| Gemini 一時エラー | 指数バックオフで最大 4 回再試行 | — | R9.1 |
| Gemini 第 1 段バッチ失敗 / スキーマ不適合 | そのバッチ除外、残り継続 | 1 | R5.9, R9.2 |
| Gemini 第 2 段ジャンル失敗 | そのジャンル通知なし、他は継続 | 1 | R9.2 |
| 存在しない ID を含む応答 | 該当項目のみ破棄 | 0 | R6.3 |
| Webhook URL 未設定 | そのジャンルをスキップして警告 | 0 | R8.7 |
| Discord 429 | `retry_after` 待機後に再送 | — | R8.5 |
| Discord 投稿の最終失敗 | エラー記録、他ジャンル継続 | 1 | R8.6 |
| 通知対象 0 件 | 投稿しない | 0 | R8.8 |

- 警告（warn）は終了コードに影響しない。エラー（error）が 1 件以上なら終了コード 1（R9.3）
- GitHub Actions は非ゼロ終了でジョブ失敗となり、リポジトリ所有者へ通知される

## Testing Strategy
- **ユニットテスト（pytest）**
  - `config`: 正常系、各種不正パターン、自動フィード展開（GitHub / コミュニティ ON・OFF / URL 重複）
  - `collector`: `tests/fixtures/` の RSS 2.0・Atom・RDF サンプル解析、ウィンドウ境界、日時欠落、HTML 除去
  - `urlnorm`: トラッキングパラメータ・末尾スラッシュ・大文字小文字・フラグメント
  - `analyzer`: `FakeLlmClient` で正常応答・存在しない ID・スキーマ不適合・固定ジャンル優先・URL を元データから付与すること
  - `selector`: 閾値・上限・ジャンル別上書き・並び順
  - `notifier`: Embed 生成、10 件 / 6000 文字での分割、429 再送、未設定スキップ（`respx` で httpx をモック）
  - `report`: 終了コード、秘密情報のマスク
- **統合テスト**: フィクスチャフィード + `FakeLlmClient` + `DryRunNotifier` でパイプライン全体を実行し、出力内容と RunReport を検証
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
| 4.1–4.3 | `urlnorm.normalize_url` / `dedup_by_url` |
| 5.1, 5.2 | `analyzer.score`（バッチ）、`llm`（`min_interval_seconds`・再試行） |
| 5.3–5.6, 5.10 | `analyzer.score`（プロンプト・後処理） |
| 5.7, 5.8 | `analyzer.digest` |
| 5.9 | `GeminiClient.generate_json`（JSON スキーマ）+ 検証 |
| 5.11 | `settings.gemini.model` |
| 6.1 | `analyzer.digest` のプロンプト |
| 6.2, 6.5 | `DigestItem` の URL 等を元データから付与 |
| 6.3 | `analyzer` の ID 検証（URL を Gemini に渡さない） |
| 6.4 | `score` の `sufficient` 判定 |
| 7.1–7.3 | `selector`、`settings.selection` / `genres[].selection` |
| 8.1–8.8 | `notifier.DiscordWebhookNotifier` |
| 9.1, 9.2 | `retry.py`、`analyzer` の失敗時処理 |
| 9.3 | `RunReport.exit_code` |
| 9.4, 9.5 | `RunReport` のサマリー・マスクフィルタ |
