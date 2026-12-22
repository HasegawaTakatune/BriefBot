---
inclusion: always
---

# Technology Stack

## 言語 / ランタイム
- Python 3.14
- パッケージ管理: [uv](https://docs.astral.sh/uv/)（`pyproject.toml` + `uv.lock`）

## 主要ライブラリ
| 用途 | ライブラリ |
|---|---|
| RSS/Atom 解析 | `feedparser` |
| HTTP 通信 | `httpx` |
| Gemini API | `google-genai`（公式 SDK） |
| 設定・データ検証 | `pydantic` |
| テスト | `pytest` |
| Lint / Format | `ruff` |
| 型チェック | `mypy` |
| YAML 読み込み | `pyyaml` |
| 再試行 | `tenacity` |
| `.env` 読み込み | `python-dotenv` |
| httpx モック（dev） | `respx` |
| 非同期テスト（dev） | `pytest-asyncio` |

## 外部サービス
- **Gemini API**（無料枠の範囲内で利用）
  - 記事は 1 件ずつではなく **まとめて送る**（無料枠のレート制限対策）
  - 使用モデルは設計フェーズで決定し、設定で切り替え可能にする
- **Discord Webhook**（Bot は使わない）
  - ジャンルごとのチャンネルに 1 つずつ Webhook URL を発行
- **GitHub Actions**（実行基盤）
  - 毎日 JST 5:37 / 17:37 に実行し、6:00・18:00 ごろに届ける（cron は UTC 指定: `37 20 * * *` / `37 8 * * *`。毎時 0 分は混雑で遅延しやすいため避ける）
  - 手動実行用に `workflow_dispatch` も用意する

## 秘密情報
- API キーと Webhook URL は **GitHub Secrets** で管理し、環境変数で受け取る
- ローカル開発では `.env` を使う（コミット禁止、`.env.example` のみコミット）

## 開発コマンド
開発・テストは Docker（`Dockerfile` + `compose.yaml`）のコンテナ内で行う（PC に Python・uv は入れない）。手順は `docs/DOCKER.md`。
```bash
docker compose build                                   # イメージ作成（依存関係の変更時も）
docker compose run --rm app                            # ドライラン
docker compose run --rm app uv run pytest              # テスト
docker compose run --rm app uv run ruff check .        # Lint
docker compose run --rm app uv run ruff format .       # Format
docker compose run --rm app uv run mypy src            # 型チェック
```

- イメージ: `python:3.14-slim` + uv（バージョン固定）。仮想環境はソース外の `/opt/venv` に置き、ソースはバインドマウントする。一般ユーザー `dev`（UID 1000）で動かす
- `compose.yaml` のサービス: `app`（実行・テスト用）と `claude`（app + Claude Code + git + gh。Issue 駆動開発をコンテナ内で完結できる。Claude のログイン情報は `claude-config`、gh のログイン情報と git の設定は `dev-config` ボリュームに保存）
- GitHub Actions の定期実行は従来どおり uv を直接使う（Docker は使わない）。CI の `docker` ジョブでイメージのビルドとテストを確認する

## コーディング規約
- 型ヒントを必ず付ける
- 外部 I/O（RSS・Gemini・Discord）はインターフェースで分離し、テストではモックに差し替える
- 小さく、テスト可能な単位で実装する
- 秘密情報をログに出力しない

## テスト方針
- `pytest` によるユニットテストを基本とする
- テストで外部 API を実際に呼ばない（フィクスチャの RSS・モックレスポンスを使う）

## 設計上の決定事項
- 重複排除は、1 回の実行で収集した記事の範囲内に加えて、**直近 24 時間に通知した記事** とも行う
  - 通知履歴（直近 24 時間分のみ）を JSON ファイルで保持し、GitHub Actions のキャッシュ（`actions/cache`）で実行間に引き継ぐ
  - キャッシュが失われた場合は、履歴なしとして動作を継続する（重複排除の精度が一時的に下がるだけ）
- Gemini API は **Interactions API**（`client.interactions.create`）で呼び出す（2026-06 GA・推奨。`generateContent` は legacy）
  - 入出力をサーバーに保存しないよう `store=false` を指定する

## 保守・セキュリティ
- 依存パッケージ・GitHub Actions・Docker イメージ（ベースイメージと uv）の更新は Dependabot（週次、グループ化）で行う
- `security` ワークフロー（週次）で pip-audit による依存の脆弱性確認と、Python のサポート期限確認を行う
- 自前コードの静的解析は CodeQL の default setup（GitHub 側の設定）で行う
- 公開リポジトリの 60 日無効化を防ぐため、`keepalive` ワークフローが毎月ワークフローを有効化し直す
