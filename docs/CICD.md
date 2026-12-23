# CI/CD

BriefBot の継続的インテグレーション（CI）と、本番実行・保守の自動化をまとめます。すべて GitHub Actions と Dependabot で動きます。

---

## 1. 全体像

| ワークフロー / 設定 | 種別 | トリガー | 内容 |
|---|---|---|---|
| [`ci`](../.github/workflows/ci.yml) | CI | main への push / すべての PR | Lint・Format・型チェック・テストと、Docker 環境の確認 |
| [`security`](../.github/workflows/security.yml) | CI（セキュリティ） | 毎週月曜 9:00 / 依存を変える PR / 手動 | pip-audit による依存の脆弱性確認、Python のサポート期限確認 |
| [`news-digest`](../.github/workflows/news-digest.yml) | 本番実行 | 毎日 JST 5:37・17:37 / 手動 | ニュースの収集・分析・Discord への通知 |
| [`keepalive`](../.github/workflows/keepalive.yml) | 保守 | 毎月 1 日 9:00 / 手動 | 定期実行のワークフローを有効化し直す |
| [Dependabot](../.github/dependabot.yml) | 保守 | 毎週月曜 9:00 / 脆弱性の公開時 | 依存・アクション・Docker イメージの更新 PR を作る |
| CodeQL（default setup） | CI（セキュリティ） | push / PR / 毎週 | 自前のコードの静的解析（GitHub 側の設定） |

時刻はすべて JST です（cron は UTC で指定）。

---

## 2. CI（`ci` ワークフロー）

- トリガー: `main` への push と、すべての Pull Request
- 権限: `contents: read`
- `concurrency`（ワークフロー × ref）で、同じブランチの古い実行は新しい push で取り消します

### `check` ジョブ（品質チェック）

| # | ステップ | コマンド |
|---|---|---|
| 1 | 依存のインストール | `uv sync --frozen`（Python は `.python-version` に従って uv が用意） |
| 2 | Lint | `uv run ruff check .` |
| 3 | Format の確認 | `uv run ruff format --check .` |
| 4 | 型チェック | `uv run mypy src`（strict） |
| 5 | テスト | `uv run pytest` |

### `docker` ジョブ（開発環境の確認）

`Dockerfile` / `compose.yaml` が壊れていないことを確認します。

| # | ステップ | 内容 |
|---|---|---|
| 1 | イメージのビルド | `docker compose build`（`app` / `claude`） |
| 2 | コンテナ内のテスト | `docker compose run --rm -T app uv run --frozen pytest -p no:cacheprovider` |
| 3 | Claude Code の起動確認 | `claude --version` |
| 4 | git / gh の動作確認 | バージョン表示、gh の credential helper の設定、`git status` |

ランナーの UID（1001）とコンテナの `dev`（1000）が異なりマウント先に書き込めないため、コンテナ内のテストでは pytest のキャッシュを使いません。

### マージの基準（決まり事）

次の基準は **運用上の決まり事** で、GitHub の設定では強制していません（`main` にブランチ保護はなく、ルールセット `main-rules` は無効のまま）。マージする人が守ります。

- `main` へ直接 push せず、必ず PR を経由する
- PR は `check` と `docker` の両ジョブが成功してからマージする
- 依存を変える PR（`pyproject.toml` / `uv.lock` / `.python-version`）では、`security` ワークフローの `pip-audit` も成功していることを確認する

ブランチ名・コミットメッセージなどの決まり事は [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

---

## 3. セキュリティチェック（`security` ワークフロー）

| ジョブ | 内容 | 失敗の条件 |
|---|---|---|
| `dependencies` | `uv export --frozen --all-groups` で `uv.lock` の全依存をハッシュ付きで書き出し、`uvx pip-audit --strict` で確認する | 既知の脆弱性が 1 件でもある |
| `python-runtime` | endoflife.date の API で `.python-version`（3.14）のサポート期限を確認する | サポート終了済み（180 日以内なら警告のみ） |

詳細は [SECURITY.md](SECURITY.md) を参照してください。

---

## 4. CD（本番実行: `news-digest` ワークフロー）

BriefBot はデプロイ先のサーバーを持たず、**main ブランチのコードがそのまま次回の実行で使われる** 形のデリバリーです。

- コード・設定（`config/*.yaml`）を main にマージすると、次回の定期実行（JST 5:37 / 17:37）から反映されます
- すぐに確認したい場合は、「Actions」タブの「news-digest」→「Run workflow」で手動実行します。`dry_run` にチェックを入れると、Discord に投稿せずにログで内容を確認できます
- 本番では `uv sync --frozen --no-dev` で開発用の依存を除いて入れます
- 通知履歴は `actions/cache` で実行間に引き継ぎます

ジョブの手順・終了コード・通知履歴の扱いは [BACKEND.md](BACKEND.md) を参照してください。

### 失敗時の通知

- ジョブが失敗すると、GitHub からリポジトリ所有者にメールが届きます
- 「Actions」タブで実行を開き、ログ末尾のサマリーを確認します。よくある原因と対処は [SETUP.md](SETUP.md) を参照してください
- 失敗した実行の「Re-run」は当時のコミットで動きます。修正後のコードで動かしたい場合は「Run workflow」から実行します

---

## 5. 保守の自動化

### Dependabot

| 対象（ecosystem） | 内容 | グループ |
|---|---|---|
| `uv` | Python パッケージ（`pyproject.toml` / `uv.lock`） | `python-dependencies` |
| `github-actions` | ワークフローで使うアクション（SHA 固定のまま更新） | `github-actions` |
| `docker` | `Dockerfile` のベースイメージと uv | `docker` |

- 毎週月曜 9:00（JST）に確認し、通常の更新は ecosystem ごとに 1 つの PR にまとめます（脆弱性の修正は個別の PR）
- 同時に開く PR は ecosystem ごとに 5 件までです
- Python のベースイメージのマイナー・メジャー更新は行いません（`.python-version` と `pyproject.toml` と揃えて手動で更新する）
- CI が成功したら PR をマージします

### keepalive

公開リポジトリでは 60 日間更新がないと定期実行のワークフローが自動で無効になります。`keepalive` が毎月 1 日に `news-digest` / `security` / `keepalive` を `gh workflow enable` で有効化し直し、期限をリセットします（コミットは作りません）。

---

## 6. ローカルでの確認

CI と同じチェックを、コミット前に Docker コンテナ内で実行できます（手順は [DOCKER.md](DOCKER.md)）。

```bash
docker compose run --rm app uv run ruff check .
docker compose run --rm app uv run ruff format --check .
docker compose run --rm app uv run mypy src
docker compose run --rm app uv run pytest
docker compose run --rm app            # ドライラン（.env に GEMINI_API_KEY が必要）
```
