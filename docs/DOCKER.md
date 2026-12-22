# Docker 環境のセットアップ手順

開発・テスト・手元での動作確認は、Docker コンテナの中で行います。
Python 3.14・uv・依存パッケージはすべてコンテナに入るため、PC に Python や uv を入れる必要はありません。

本番の定期実行（GitHub Actions）の設定は [SETUP.md](SETUP.md) を参照してください。GitHub Actions は Docker を使いません。

| サービス（`compose.yaml`） | 内容 |
|---|---|
| `app` | BriefBot の実行・テスト用（Python 3.14 + uv + 依存パッケージ） |
| `claude` | `app` に Claude Code・git・GitHub CLI（`gh`）を加えた AI 開発用 |

---

## 1. Docker のインストール

[Docker Desktop](https://docs.docker.com/get-started/get-docker/)（Windows / Mac）または Docker Engine + Compose プラグイン（Linux）をインストールします。

---

## 2. `.env` の作成

リポジトリ直下で `.env.example` をコピーして `.env` を作り、値を記入します（`.env` はコミットされません）。

```bash
cp .env.example .env
```

| 変数 | 値 |
|---|---|
| `GEMINI_API_KEY` | Gemini API キー（取得方法は [SETUP.md の手順 1](SETUP.md#1-gemini-api-キーの取得)） |
| `DISCORD_WEBHOOK_IT_SECURITY` ほか 3 つ | ジャンルごとの Webhook URL（作成方法は [SETUP.md の手順 2](SETUP.md#2-discord-チャンネルと-webhook-の作成)） |

- テスト・Lint・型チェックだけなら `.env` がなくても動きます
- ドライランでも Gemini API は呼び出すため、BriefBot を動かすときは `GEMINI_API_KEY` が必須です

---

## 3. イメージの作成

```bash
docker compose build
```

初回と、`pyproject.toml` / `uv.lock`（依存パッケージ）を変えたときだけ実行します。

---

## 4. 使い方

### BriefBot を動かす

```bash
docker compose run --rm app                                    # ドライラン（Discord に投稿しない・履歴も更新しない）
docker compose run --rm app uv run python -m briefbot          # 実際に投稿し、.briefbot/history.json に履歴を保存
```

| オプション | 説明 |
|---|---|
| `--dry-run` | Discord に投稿せず、投稿予定の内容を標準出力に表示する。通知履歴は更新しない |
| `--config-dir DIR` | 設定ファイルのディレクトリ（既定: `config`） |
| `--window-hours N` | 収集ウィンドウ（直近 N 時間）。省略時は `settings.yaml` の `window_hours` |
| `--log-level LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR`（既定: `INFO`）。ログは標準エラー出力に出す |

例: `docker compose run --rm app uv run python -m briefbot --dry-run --log-level DEBUG`

- 通知履歴は `.briefbot/history.json` に保存されます（コミットされません）。消すと履歴なしの状態に戻ります

### テスト・Lint・型チェック

```bash
docker compose run --rm app uv run pytest                      # テスト（外部 API は呼ばない）
docker compose run --rm app uv run ruff check .                # Lint
docker compose run --rm app uv run ruff format .               # Format
docker compose run --rm app uv run mypy src                    # 型チェック
```

### 補足

- リポジトリのフォルダをコンテナの `/app` にマウントしているので、コードや `config/` の編集はイメージを作り直さずに反映されます
- 仮想環境はコンテナ内の `/opt/venv` にあり、PC 側に `.venv` は作られません
- 不要になったら `docker compose down --rmi local` でイメージごと削除できます（Claude・GitHub のログイン情報も消す場合は `-v` を付ける）
- コンテナは一般ユーザー `dev`（UID 1000）で動きます。Linux でログインユーザーの UID が 1000 以外（`id -u` で確認）の場合、
  コンテナからリポジトリに書き込めないことがあります。その場合は `sudo chmod -R a+rwX .` などで書き込みを許可してください

---

## 5. （任意）Claude Code をコンテナの中で使う

`claude` サービスを使うと、Claude Code も PC に入れずに使え、**Issue の確認 → ブランチ作成 → 実装・テスト → コミット・プッシュ → PR 作成**までを
コンテナの中で完結できます（Issue 駆動開発）。

### 初回だけ行う設定
設定は Docker ボリュームに保存されるため、2 回目以降は不要です。

1. コンテナのシェルに入り、GitHub へのログインと git のユーザー設定を行う
   ```bash
   docker compose run --rm claude bash

   # ここからコンテナ内
   gh auth login        # GitHub.com → HTTPS → 「Login with a web browser」を選ぶ
                        # 表示された 8 桁のコードを控え、表示された URL を PC のブラウザで開いて入力する
   git config --global user.name  "GitHub のユーザー名"
   git config --global user.email "GitHub に登録したメールアドレス（または noreply アドレス）"
   gh auth status       # ログインできたか確認
   exit
   ```
   - `gh auth login` の途中で「Authenticate Git with your GitHub credentials?」と聞かれたら Yes で構いません
     （イメージ側でも、github.com へのプッシュに gh のログイン情報を使うよう設定済みです）
   - GitHub のログイン情報と git の設定は Docker ボリューム `dev-config` に保存されます
2. Claude Code を起動してログインする
   ```bash
   docker compose run --rm claude
   ```
   - 起動後の案内に従ってログイン方法を選び、表示された URL を PC のブラウザで開いて認証し、表示されたコードをコンテナに貼り付けます
   - Claude のログイン情報と設定は Docker ボリューム `claude-config` に保存されます
   - API キーで使う場合は、`.env` に `ANTHROPIC_API_KEY=...` を追記します（API の従量課金になります。サブスクリプションでログインする場合は書かないでください）

### 普段の使い方

```bash
docker compose run --rm claude                                         # 通常の起動
docker compose run --rm claude claude --dangerously-skip-permissions   # 確認なしで実行させる場合
docker compose run --rm claude bash                                    # 自分でコマンドを打つ場合
```

起動したら、たとえば「Issue #20 を対応して PR を作って」のように頼めます。
Claude はコンテナ内で `gh issue view` / `git` / `uv run pytest` / `gh pr create` などを使って作業します。
自分でコンテナのシェルに入った場合も、`gh issue list`・`git push`・`uv run pytest` などをそのまま実行できます（`docker compose run` は不要）。

> **注意**
> - コンテナ内の Claude は、ログインした GitHub アカウントの権限でプッシュ・Issue / PR の操作ができます。
>   `--dangerously-skip-permissions` で動かすときは、確認なしでプッシュや PR 作成まで行える点に注意してください
> - `.env`（Gemini の API キー・Webhook URL）もマウントされるため、Claude から読める状態です。
>   確認なしで動かしているときに Claude が `python -m briefbot`（ドライランなし）を実行すると、実際に Discord に投稿されます
> - リポジトリの `.git` は PC とコンテナで共有しています。PC 側の git とコンテナ側の git を同時に操作しないでください
> - Claude Code の自動更新は無効にしています。新しいバージョンにするときは `docker compose build --no-cache claude` でイメージを作り直してください
>   （ログイン情報はボリュームにあるため消えません）
