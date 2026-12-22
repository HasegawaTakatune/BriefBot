# アーキテクチャ

BriefBot の実行環境・言語・使用ツール・コード構成と、品質を一定に保つためのルールをまとめます。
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
| GitHub Actions | 実行基盤。定期実行（JST 5:37 / 17:37）と手動実行、通知履歴の受け渡し（キャッシュ） |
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

### Docker イメージ（`Dockerfile` / `compose.yaml`）

| サービス（ステージ） | 内容 |
|---|---|
| `app` | Python 3.14 + uv（バージョン固定）+ 依存パッケージ。実行・テスト用。既定コマンドはドライラン |
| `claude` | `app` + Claude Code + git + GitHub CLI。Issue 駆動の AI 開発をコンテナ内で完結させる |

- 仮想環境はソース外の `/opt/venv` に置き、ソースはバインドマウントする（編集はイメージを作り直さずに反映）
- root ではなく一般ユーザー `dev`（UID 1000）で動かす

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
├── .kiro/                    # スペック駆動開発（steering・specs・templates）
├── .claude/skills/           # Claude Code 用 Kiro スキル（/kiro-spec-init など）
├── config/                   # 設定ファイル（YAML）
│   ├── settings.yaml         #   実行パラメータ（収集ウィンドウ・Gemini・選定条件・通知履歴）
│   ├── genres.yaml           #   4 ジャンルの定義と Webhook の環境変数名
│   ├── feeds.yaml            #   収集するフィード
│   └── topics.yaml           #   追跡する言語・フレームワークなど
├── docs/                     # ドキュメント
├── src/briefbot/             # アプリケーションコード
├── tests/                    # pytest（fixtures/ にテスト用フィード）
├── Dockerfile / compose.yaml # ローカル開発環境
├── pyproject.toml / uv.lock  # 依存とツール設定
└── .env.example              # ローカル用の環境変数サンプル
```

### モジュール構成（`src/briefbot/`）

パイプラインの段ごとにモジュールを分けています。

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

### 設計の原則

- **外部 I/O の分離**: RSS・Gemini・Discord は `LlmClient` / `Notifier` のプロトコルで分離し、テストではフェイク（`FakeLlmClient` など）や `respx` に差し替える
- **元データの優先**: URL・配信元・公開日時・重要度は Gemini の出力ではなく、収集した元データから付ける（存在しない URL を通知しない）
- **部分的な失敗で止めない**: フィード 1 件・バッチ 1 つ・ジャンル 1 つの失敗はその範囲だけをスキップし、残りの処理を続ける
- **設定で変える**: フィード・追跡対象・ジャンル・閾値・モデルはコードを変えずに `config/` で変更できる

---

## 5. 品質を保つためのルール

### コーディング規約

| ルール | 内容 |
|---|---|
| 型ヒント | すべての関数に付ける。`mypy --strict`（pydantic プラグイン有効）を通す |
| 命名 | モジュール・関数・変数は `snake_case`、クラスは `PascalCase`、定数は `UPPER_SNAKE_CASE` |
| 行の長さ | 100 文字（ruff） |
| Lint ルール | ruff の `E` `F` `W` `I`（import 順）`B` `UP` `SIM` `RUF`。日本語の全角記号のため `RUF001`〜`RUF003` は無効 |
| Format | `ruff format`（CI で `--check`） |
| 設定の検証 | 設定モデルは `extra="forbid"`（項目名の打ち間違いを検出）。問題はすべて集めてから報告する |
| 秘密情報 | ログ・例外メッセージに API キーや Webhook URL を出さない（[SECURITY.md](SECURITY.md)） |
| 単位 | 小さく、テスト可能な単位で実装する |

### テスト方針

- `pytest` によるユニットテストを基本とし、テストファイルは `tests/test_<module>.py` に置く
- **外部 API を実際に呼ばない**。フィードは `tests/fixtures/feeds/`（RSS 2.0 / Atom / RDF）、Gemini は `FakeLlmClient`、HTTP は `respx` を使う
- 時刻・待機（`sleep`）・時計（`clock`）は引数で差し替えられるようにし、待たずにテストする
- 同梱の設定ファイル（`config/*.yaml`）が読み込めることもテストする（`test_bundled_config.py`）

### チェックの実行

コミット前に、コンテナ内で以下を実行します（CI でも同じものを実行します）。

```bash
docker compose run --rm app uv run ruff check .          # Lint
docker compose run --rm app uv run ruff format --check . # Format の確認
docker compose run --rm app uv run mypy src              # 型チェック
docker compose run --rm app uv run pytest                # テスト
```

### 開発の進め方（決まり事）

- 新機能は [CLAUDE.md](../CLAUDE.md) のスペック駆動開発（要件 → 設計 → タスク → 実装）で進め、各フェーズで承認を得る
- 実装は `tasks.md` のタスク単位で 1 つずつ行う。要件・設計の変更が必要なら、先にスペック文書を更新する
- 小さな修正・バグ修正はスペック不要。Issue ごとにブランチを切り、PR で CI が緑になってからマージする
- 依存の更新は Dependabot の PR で行い、CI が緑ならマージする

これらは GitHub の設定で強制していない運用上の決まり事です（[CICD.md](CICD.md) の「マージの基準」）。
ブランチ名・コミットメッセージ・PR の書き方は [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。
