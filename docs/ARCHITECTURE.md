# アーキテクチャ

BriefBot の実行環境・言語・使用ツール・コード構成をまとめます。守るべき設計の原則と規約は [`.kiro/steering/`](../.kiro/steering/) を参照してください。
各処理の詳しい挙動は [BACKEND.md](BACKEND.md)（GitHub Actions・Gemini API）と [FRONTEND.md](FRONTEND.md)（Discord への投稿）を参照してください。

---

## 1. システム構成

BriefBot は常駐サーバーを持たない **バッチ** です。GitHub Actions が 1 日 2 回起動し、1 回の実行で収集から通知までを行って終了します。

```mermaid
flowchart LR
    subgraph GHA["GitHub Actions（news-digest ワークフロー）"]
        direction TB
        Cache[("actions/cache<br/>通知履歴 history.json")]
        App["python -m briefbot"]
        Cache -- 復元 --> App
        App -- 保存 --> Cache
    end
    Feeds["ニュースサイト<br/>RSS / Atom / RDF"] -- HTTP GET --> App
    App -- "Interactions API<br/>（採点・要約）" --> Gemini["Gemini API<br/>（無料枠）"]
    App -- "Webhook POST" --> Discord["Discord<br/>ジャンル別 4 チャンネル"]
    Secrets["GitHub Secrets"] -. 環境変数 .-> App
```

| 要素 | 役割 |
|---|---|
| GitHub Actions | 実行基盤。定期実行と手動実行、通知履歴の受け渡し（キャッシュ） |
| RSS フィード | 記事の取得元。`config/feeds.yaml` と `config/topics.yaml` から展開する |
| Gemini API | 記事のジャンル判定・重要度の採点（第 1 段）と、同じ出来事のまとめ・日本語の見出しと要約（第 2 段） |
| Discord Webhook | 通知先（Bot は使わない）。ジャンルごとのチャンネルに 1 つずつ Webhook を発行する |
| GitHub Secrets | Gemini API キーと Webhook URL を保管し、環境変数で渡す |

---

## 2. 環境・言語

| 項目 | 内容 |
|---|---|
| 言語 | Python 3.14（`.python-version`。`pyproject.toml` の `requires-python = ">=3.14,<3.15"`） |
| パッケージ管理 | [uv](https://docs.astral.sh/uv/)（`pyproject.toml` + `uv.lock`。CI・本番は `uv sync --frozen` でロックどおりに入れる） |
| 本番の実行環境 | GitHub Actions の `ubuntu-latest`（Docker は使わず uv を直接使う） |
| ローカル開発環境 | Docker（`python:3.14-slim` + uv）。PC に Python・uv は入れない。手順は [DOCKER.md](DOCKER.md) |
| タイムゾーン | `Asia/Tokyo`（`config/settings.yaml` の `timezone`） |

Docker のサービス構成と使い方は [DOCKER.md](DOCKER.md) を参照してください。

---

## 3. 使用ライブラリ・ツール

### 実行時の依存

| 用途 | ライブラリ |
|---|---|
| RSS / Atom / RDF の解析 | `feedparser` |
| HTTP 通信（フィード取得・Discord 投稿） | `httpx`（非同期） |
| Gemini API | `google-genai`（公式 SDK。Interactions API を使うため 3.9 以上） |
| 設定・データの検証 | `pydantic` |
| YAML の読み込み | `pyyaml` |
| 再試行 | `tenacity` |
| `.env` の読み込み（ローカル用） | `python-dotenv` |

### 開発用の依存（`dependency-groups.dev`）

| 用途 | ツール |
|---|---|
| テスト | `pytest`、`pytest-asyncio`（非同期テスト）、`respx`（httpx のモック） |
| Lint / Format | `ruff` |
| 型チェック | `mypy`（`types-PyYAML`） |

### 開発プロセスのツール

| ツール | 用途 |
|---|---|
| Kiro スタイルのスペック駆動開発（`.kiro/`、`.claude/skills/` の Kiro スキル） | 要件 → 設計 → タスク → 実装の順に、フェーズごとに承認を得て進める（[CLAUDE.md](../CLAUDE.md)） |
| Claude Code | AI による開発支援（コンテナ内でも利用可能） |
| Dependabot / CodeQL / pip-audit | 依存の更新と脆弱性の検出（[SECURITY.md](SECURITY.md)、[CICD.md](CICD.md)） |

---

## 4. ディレクトリ構成

```
BriefBot/
├── .github/
│   ├── workflows/            # news-digest（本番）/ ci / security / keepalive
│   └── dependabot.yml
├── .kiro/                    # スペック駆動開発（steering・specs・hooks・settings）
├── .claude/skills/           # Claude Code 用 Kiro スキル（/kiro-spec-init など）
├── config/                   # 設定ファイル（YAML）
│   ├── settings.yaml         #   実行パラメータ（収集ウィンドウ・Gemini・選定条件・通知履歴）
│   ├── genres.yaml           #   4 ジャンルの定義と Webhook の環境変数名
│   ├── feeds.yaml            #   収集するフィード
│   └── topics.yaml           #   追跡する言語・フレームワークなど
├── docs/                     # ドキュメント
├── src/briefbot/             # アプリケーションコード
├── tests/                    # pytest（fixtures/ にテスト用フィード）
├── .devcontainer/            # VS Code でコンテナの中を開く設定
├── .vscode/extensions.json   # 推奨する VS Code の拡張機能
├── Dockerfile / compose.yaml # ローカル開発環境
├── pyproject.toml / uv.lock  # 依存とツール設定
└── .env.example              # ローカル用の環境変数サンプル
```

### モジュール構成（`src/briefbot/`）

各モジュールの役割と依存関係です。

```mermaid
flowchart LR
    main["__main__<br/>CLI"] --> pipeline
    pipeline --> config & history & collector & urlnorm & analyzer & selector & notifier & report
    analyzer --> llm --> retry
```

| モジュール | 役割 |
|---|---|
| `__main__.py` | CLI エントリーポイント（引数解析・ログ設定・秘密情報マスクの導入・終了コード） |
| `pipeline.py` | 全体のオーケストレーション（Load → Collect → Dedup → Score → Select → Digest → Notify → Save） |
| `config.py` | `config/*.yaml` の読み込みと検証、追跡対象からのフィード展開 |
| `models.py` | ドメインモデル（`Article`、`ScoredArticle`、`DigestItem` など） |
| `collector.py` | フィードの並行取得・解析、収集ウィンドウ内の記事の抽出 |
| `urlnorm.py` | URL の正規化と、正規化 URL による重複排除 |
| `history.py` | 通知履歴（直近 24 時間）の読み込み・照合・記録・保存 |
| `analyzer.py` | Gemini による第 1 段（採点）・第 2 段（グループ化と要約）とプロンプト・応答の検証 |
| `llm.py` | `LlmClient` プロトコルと Gemini 実装（フォールバック・呼び出し間隔・合計時間の管理）、テスト用フェイク |
| `retry.py` | 一時的エラーの判定と指数バックオフによる再試行 |
| `selector.py` | 重要度の閾値と件数の上限による選定 |
| `notifier.py` | Discord Webhook への投稿（メッセージ分割・再試行）とドライラン出力 |
| `report.py` | 実行レポート（集計・警告・エラー・終了コード）とログの秘密情報マスク |

---

## 5. 設計の原則・規約

守るべき方針と規約は `.kiro/steering/` を正とし、このファイルには書き写しません。

| 内容 | 参照先 |
|---|---|
| 設計の原則・コーディング規約・テスト方針 | [tech.md](../.kiro/steering/tech.md) |
| モジュール分割・設定の置き場所・命名規則 | [structure.md](../.kiro/steering/structure.md) |
| コミット前のチェック・ブランチ・PR・マージの基準 | [CONTRIBUTING.md](CONTRIBUTING.md) |
