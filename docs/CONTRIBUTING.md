# 開発への参加手順

BriefBot を開発するときの決まり事をまとめます。ここに書く内容は GitHub の設定で強制していない **運用上の決まり事** です。

開発環境の作り方は [DOCKER.md](DOCKER.md)、コードの品質ルールは [ARCHITECTURE.md の「品質を保つためのルール」](ARCHITECTURE.md#5-品質を保つためのルール) を参照してください。

---

## 1. 作業の進め方を選ぶ

| 変更の種類 | 進め方 |
|---|---|
| 新機能・振る舞いの大きな変更 | スペック駆動開発（要件 → 設計 → タスク → 実装）。各フェーズで承認を得てから次へ進む（[CLAUDE.md](../CLAUDE.md)） |
| バグ修正・小さな改善 | スペック不要。Issue を立てて（または既存の Issue を使って）ブランチを切る |
| 設定の変更（フィード・追跡対象・閾値など） | スペック不要。`config/*.yaml` を変更する（[CONFIG.md](CONFIG.md)） |
| ドキュメントの変更 | スペック不要 |
| 依存の更新 | Dependabot の PR を使う（[CICD.md](CICD.md)） |

判断に迷う場合は、スペックが必要かどうかを先に相談します。
実装中に要件・設計の変更が必要になったら、コードより先にスペック文書（`.kiro/specs/<feature>/`）を更新して承認を得ます。

### スペック駆動開発のコマンド（Kiro スキル）

コマンドは Kiro のスキル（`.claude/skills/kiro-*`）を使います。

| フェーズ | 成果物 | コマンド |
|---|---|---|
| 初期化 | `.kiro/specs/<feature>/spec.json` | `/kiro-spec-init <機能の説明>` |
| 要件 | `requirements.md`（EARS 形式） | `/kiro-spec-requirements <feature>` |
| 設計 | `design.md` | `/kiro-spec-design <feature>` |
| タスク | `tasks.md` | `/kiro-spec-tasks <feature>` |
| 実装 | コード + テスト | `/kiro-impl <feature> <タスク番号>` |

| 用途 | コマンド |
|---|---|
| 着手前に進め方を判断する（既存スペックの更新か・新規スペックか・スペック不要か） | `/kiro-discovery <やりたいこと>` |
| 進捗を確認する | `/kiro-spec-status <feature>` |
| steering（`.kiro/steering/`）を作成・同期する | `/kiro-steering` |
| 既存コードとの差分を分析する / 設計をレビューする / 実装後に統合を確認する | `/kiro-validate-gap` / `/kiro-validate-design` / `/kiro-validate-impl` |

- 実装は `tasks.md` のタスク単位で 1 つずつ行い、完了したら `[x]` を付ける（`/kiro-impl` はタスク番号を指定して実行する）
- スペック文書のテンプレートは、Kiro の環境構築で生成された `.kiro/settings/templates/` を正とする
- `spec.json` は Kiro の形式（`approvals.<フェーズ>.generated` / `approved`）で管理する

---

## 2. ブランチ

- `main` から切り、`main` へ直接 push しない
- 名前は `<種別>/<内容>` にする

| 種別 | 用途 | 例 |
|---|---|---|
| `feat/` | 新機能・追加 | `feat/docker-dev-env`、`feat/add-langs-and-ai-feeds` |
| `fix/` | バグ修正。Issue があれば番号を入れる | `fix/issue-25`、`fix/issues-19-20` |
| `docs/` | ドキュメント | `docs/reorganize-setup-docs` |
| `chore/` | 保守・ツール・依存（手動） | `chore/python-3.14` |
| `ci/` | ワークフロー・Dependabot の設定 | `ci/<内容>` |

Dependabot のブランチ（`dependabot/...`）は自動で作られます。

---

## 3. コミットメッセージ

[Conventional Commits](https://www.conventionalcommits.org/ja/) の形式で書きます。

```
<type>(<scope>): <要約>

<本文（任意）: 何を・なぜ変えたか>
```

| type | 用途 |
|---|---|
| `feat` | 新機能 |
| `fix` | バグ修正 |
| `docs` | ドキュメントのみの変更 |
| `chore` | 保守・ツール・依存の更新（Dependabot は `chore(deps)`） |
| `ci` | ワークフロー・Dependabot の設定 |
| `refactor` / `test` | 振る舞いを変えないコード整理 / テストのみの変更 |

- `scope` は任意で、モジュール名や領域を書く（例: `llm`、`analyzer`、`notifier`、`config`、`docker`、`dependabot`）
- 要約は英語・日本語のどちらでもよい（これまでのコミットは主に英語）
- 1 つのコミットには 1 つの目的の変更だけを入れる

---

## 4. Pull Request

### タイトル

コミットと同じ `<type>(<scope>): <要約>` の形式で、要約は日本語で書きます（例: `fix: 英語記事でも見出しと要約を日本語で出力する`）。

### 本文

次の見出しで書きます。

```markdown
## 概要
何を・なぜ変えるか。Issue があれば `Closes #<番号>` を書く。
スペックとの関係（スペックに沿った実装か、スペック不要の修正か）も書く。

## 原因（バグ修正の場合）

## 変更内容
ファイル・モジュールごとの変更点。

## テスト
- 追加・変更したテスト
- 実行したチェック（ruff check / ruff format / mypy / pytest）と結果
- 確認できていないこと（実際の Gemini・Discord での動作など）
```

### マージ

- `ci` ワークフローの `check` と `docker` の両ジョブが成功してからマージする
- 依存を変える PR では `security` ワークフローの `pip-audit` も成功していることを確認する
- 確認できていないことがあれば PR に書き、必要ならマージ後に手動実行（ドライラン）で確認する

---

## 5. コミット前のチェック

Docker コンテナ内で、CI と同じチェックを実行します。

```bash
docker compose run --rm app uv run ruff format .         # 整形
docker compose run --rm app uv run ruff check .          # Lint
docker compose run --rm app uv run mypy src              # 型チェック
docker compose run --rm app uv run pytest                # テスト
```

> Windows で Docker を使わずに直接 pytest を実行すると、タイムゾーンデータがなく `Asia/Tokyo` を解決できないため、一部のテストが失敗します。テストはコンテナ内で実行してください。

### 守ること

- テストで外部 API（RSS・Gemini・Discord）を実際に呼ばない
- API キー・Webhook URL をコード・ログ・コミットに含めない（`.env` はコミットしない。[SECURITY.md](SECURITY.md)）
- 振る舞いを変えたらテストを追加・更新する
- 設定の項目や挙動を変えたら、関係するドキュメント（`docs/`）も更新する

---

## 6. 変更履歴

変更履歴ファイル（`CHANGELOG.md`）は作りません。変更の経緯は次で追います。

| 何を知りたいか | 見る場所 |
|---|---|
| いつ・何が変わったか | マージ済みの Pull Request と `main` のコミット履歴 |
| 新機能の要件・設計の判断 | `.kiro/specs/<feature>/`（requirements / design / tasks） |
| プロジェクト全体の前提 | `.kiro/steering/` |
