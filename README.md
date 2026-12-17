# BriefBot

複数のニュースサイトの RSS フィードから記事を集め、Gemini API で重要度付け・ジャンル判定・重複排除・要約を行い、
重要なニュースだけをジャンル別の Discord チャンネルへ Webhook で通知するバッチです。
GitHub Actions で毎日 **JST 6:00 / 18:00 ごろ** に届くよう実行します（開始は 5:37 / 17:37）。

| ジャンル | Discord Webhook の Secret 名 |
|---|---|
| IT・ITエンジニア・脆弱性 | `DISCORD_WEBHOOK_IT_SECURITY` |
| 言語・フレームワーク | `DISCORD_WEBHOOK_LANG_FRAMEWORK` |
| 経済 | `DISCORD_WEBHOOK_ECONOMY` |
| 政治・国内・国際 | `DISCORD_WEBHOOK_SOCIETY` |

## 処理の流れ
1. `config/*.yaml` を読み込み、直近 24 時間の通知履歴（`.briefbot/history.json`）を読み込む
2. 全フィードを取得し、直近 12 時間に公開された記事を集める
3. 同じ URL の記事をまとめ、直近 24 時間に通知済みの URL の記事を除く
4. Gemini（第 1 段）でジャンル・重要度（1〜5）・要約の根拠の有無を判定する
5. 重要度が閾値（既定 4）以上の記事を候補にする
6. Gemini（第 2 段）でジャンルごとに同じ出来事をまとめ、日本語の見出しと 200 文字以内の要約を作る。
   直近 24 時間に同じジャンルで通知済みの出来事は除く（新しい事実が加わった続報は通知する）
7. 1 ジャンルあたり最大 10 件（既定）を Discord に投稿し、投稿に成功した記事を通知履歴に記録・保存する

エラーが 1 件以上あると終了コード 1（設定エラーは 2）で終了し、GitHub Actions のジョブが失敗します。

## セットアップ
詳しい手順は [docs/SETUP.md](docs/SETUP.md) を参照してください。概要は次のとおりです。

1. [Google AI Studio](https://aistudio.google.com/apikey) で Gemini API キーを作成する（無料枠）
2. Discord にジャンルごとのチャンネルを 4 つ作り、それぞれ「連携サービス → ウェブフック」で Webhook URL を発行する
3. GitHub の「Settings → Secrets and variables → Actions」に次の 5 つの Secret を登録する
   - `GEMINI_API_KEY`
   - `DISCORD_WEBHOOK_IT_SECURITY` / `DISCORD_WEBHOOK_LANG_FRAMEWORK` / `DISCORD_WEBHOOK_ECONOMY` / `DISCORD_WEBHOOK_SOCIETY`
4. 「Actions → news-digest → Run workflow」で `dry_run` にチェックして実行し、ログで内容を確認する

Webhook の Secret が未登録のジャンルは、投稿をスキップして警告を出します（エラーにはなりません）。

## 実行方法

### GitHub Actions（`.github/workflows/news-digest.yml`）
- 定期実行: 毎日 JST 5:37 / 17:37 に開始（cron `37 20 * * *` / `37 8 * * *`）。毎時 0 分の混雑を避けて少し早めに開始し、6:00 / 18:00 ごろに届くようにしています
- 手動実行: 「Run workflow」から。`dry_run` にチェックすると Discord に投稿せず、投稿予定の内容をログに出力します
- 通知履歴は GitHub Actions のキャッシュ（`actions/cache/restore` / `save`）で実行間に引き継ぎます
  - 実行ごとに `briefbot-history-<run_id>-<run_attempt>` のキーで保存し、次の実行で最新のものを復元します
  - 一部のジャンルの投稿が失敗した実行でも、投稿済みの記事の履歴は保存します。ドライランでは保存しません
  - キャッシュが削除された場合（7 日間未使用など）は、履歴なしとして動作を継続します

### ローカル（Docker・推奨）
PC に Python や uv を入れずに、コンテナの中で動かせます（Docker Desktop などが必要。詳細は [docs/SETUP.md](docs/SETUP.md#5-a-docker-で動かす推奨)）。

```bash
cp .env.example .env                                     # GEMINI_API_KEY と Webhook URL を記入
docker compose build                                     # 初回と、依存パッケージを変えたときだけ
docker compose run --rm app                              # ドライラン
docker compose run --rm app uv run python -m briefbot    # 実際に投稿
docker compose run --rm app uv run pytest                # テスト（ruff / mypy も同じ形で実行できる）
docker compose run --rm claude                           # コンテナ内で Claude Code を起動（git・gh 入りで Issue 駆動開発ができる）
```

リポジトリのフォルダをコンテナにマウントしているので、コードや設定の編集はそのまま反映されます。
Claude Code・git・GitHub CLI もコンテナに入っているため、Issue の確認からコミット・プッシュ・PR 作成までコンテナ内で完結します（初回の設定・注意点は [docs/SETUP.md](docs/SETUP.md#claude-code-をコンテナの中で使う任意)）。

### ローカル（uv を PC に入れる場合）
```bash
uv sync
cp .env.example .env                      # GEMINI_API_KEY と Webhook URL を記入
uv run python -m briefbot --dry-run       # Discord に投稿せず内容を標準出力に表示（履歴も更新しない）
uv run python -m briefbot                 # 実際に投稿し、.briefbot/history.json に履歴を保存
```

| オプション | 説明 |
|---|---|
| `--dry-run` | Discord に投稿せず、投稿予定の内容を標準出力に表示する。通知履歴は更新しない |
| `--config-dir DIR` | 設定ファイルのディレクトリ（既定: `config`） |
| `--window-hours N` | 収集ウィンドウ（直近 N 時間）。省略時は `settings.yaml` の `window_hours` |
| `--log-level LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR`（既定: `INFO`）。ログは標準エラー出力に出す |

ドライランでも Gemini API は呼び出すため、`GEMINI_API_KEY` は必須です。

## 設定（`config/`）
| ファイル | 内容 |
|---|---|
| `settings.yaml` | 収集ウィンドウ、Gemini のモデル・バッチサイズ・呼び出し間隔、選定条件（閾値・上限）、通知履歴のパスと保持時間 |
| `genres.yaml` | 4 ジャンルの定義、Webhook URL の環境変数名、ジャンル別の選定条件の上書き |
| `feeds.yaml` | 収集するフィード（固定ジャンル または `auto`＝Gemini がジャンルを判定） |
| `topics.yaml` | 追跡する言語・フレームワーク・ゲームエンジン・OS など（キーワード・公式フィード・GitHub リポジトリ） |

### 追跡する言語・フレームワークを変更する
`config/topics.yaml` を編集して main にコミットするだけで、次回実行から反映されます。
`github: owner/repo` を書くと、そのリポジトリの Releases（`releases.atom`）も自動で収集します。
一時的に止めたい場合は `enabled: false` を追加します（例は [docs/SETUP.md](docs/SETUP.md#運用-追跡する言語フレームワークを変更する)）。

## 開発
```bash
uv run pytest          # テスト（外部 API は呼ばない）
uv run ruff check .    # Lint
uv run ruff format .   # Format
uv run mypy src        # 型チェック
```

Kiro スタイルのスペック駆動開発を採用しています。詳細は [CLAUDE.md](CLAUDE.md) と `.kiro/` を参照してください。

```
.kiro/steering/   プロジェクト全体の前提（product / tech / structure）
.kiro/specs/      機能ごとのスペック（requirements → design → tasks）
.kiro/templates/  スペック文書テンプレート
.claude/commands/ Claude Code 用スラッシュコマンド（/spec-init など）
```

## ライセンス

[MIT License](LICENSE)
