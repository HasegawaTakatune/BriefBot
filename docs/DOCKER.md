# Docker 環境のセットアップ手順

開発・テスト・手元での動作確認は、Docker コンテナの中で行います。
Python 3.14・uv・依存パッケージはすべてコンテナに入るため、PC に Python や uv を入れる必要はありません。

**ローカルの開発では Gemini API を使いません。** テストは Gemini の代わりに偽のクライアントを使うため、API キーも `.env` も不要です。
実際の Gemini を使う動作確認は、GitHub Actions の手動実行（ドライラン）で行います（[SETUP.md の「動作確認」](SETUP.md#4-動作確認)）。

本番の定期実行（GitHub Actions）の設定は [SETUP.md](SETUP.md) を参照してください。GitHub Actions は Docker を使いません。

| サービス（`compose.yaml`） | 内容 |
|---|---|
| `app` | BriefBot の実行・テスト用（Python 3.14 + uv + 依存パッケージ） |
| `claude` | `app` に Claude Code・git・GitHub CLI（`gh`）を加えた AI 開発用 |

---

## 1. Docker のインストール

[Docker Desktop](https://docs.docker.com/get-started/get-docker/)（Windows / Mac）または Docker Engine + Compose プラグイン（Linux）をインストールします。

### Windows: WSL 2 のインストール（Docker Desktop より先に行う）

Windows の Docker Desktop は、WSL 2（Windows 上で Linux を動かす仕組み）の上でコンテナを動かします。
対応する Windows のバージョンなどの条件は [Docker の公式手順](https://docs.docker.com/desktop/setup/install/windows-install/) を参照してください。

1. PowerShell を**管理者として実行**し、WSL をインストールする
   ```powershell
   wsl --install --no-distribution
   ```
   - `--no-distribution` は、Ubuntu などの Linux を一緒に入れない指定です（BriefBot の開発では使いません）
2. PC を再起動する
3. PowerShell で、WSL のバージョンが 2.1.5 以上であることを確認する
   ```powershell
   wsl --version
   ```
   - 2.1.5 より古い場合は、管理者の PowerShell で `wsl --update` を実行します
4. Docker Desktop をインストールして起動する
   - インストール中に「Use WSL 2 instead of Hyper-V」が表示されたら、チェックを付けたままにします
5. Docker が動くことを確認する
   ```powershell
   docker version
   docker compose version
   docker run --rm hello-world
   ```

仮想化に関するエラーが出る場合は、タスクマネージャーの「パフォーマンス」→「CPU」で「仮想化」が「有効」か確認し、無効なら BIOS / UEFI で有効にします。
WSL の詳細は [Microsoft の公式手順](https://learn.microsoft.com/ja-jp/windows/wsl/install) を参照してください。

---

## 2. イメージの作成

```bash
docker compose build
```

初回と、`pyproject.toml` / `uv.lock`（依存パッケージ）を変えたときだけ実行します。

---

## 3. 使い方

### コンテナのシェルに入る

```bash
docker compose run --rm app bash
```

終わるときは `exit` を実行します。VS Code で開発する場合は[手順 6](#6-任意vs-code-でコンテナの中を開く)を参照してください。

> **注意**: 次のコマンドは BriefBot 本体のドライランを実行し、`GEMINI_API_KEY` があると Gemini API を呼び出します。開発では使いません。
> - `docker compose run --rm app`（後ろにコマンドを付けない場合）
> - `docker compose up`（`app` も起動するため）

### テスト・Lint・型チェック

コマンドは [CONTRIBUTING.md の「コミット前のチェック」](CONTRIBUTING.md#5-コミット前のチェック) を参照してください。

### 設定ファイル（`config/*.yaml`）の検証

```bash
docker compose run --rm app uv run python -c "from pathlib import Path; from briefbot.config import load_config; load_config(Path('config'))"
```

`ConfigError` が表示されなければ問題ありません（`uv` のビルドのログは表示されます）。問題があれば、エラーの最後に一覧が出ます。

### 補足

- リポジトリのフォルダをコンテナの `/app` にマウントしているので、コードや `config/` の編集はイメージを作り直さずに反映されます
- 仮想環境はコンテナ内の `/opt/venv` にあり、PC 側に `.venv` は作られません
- 不要になったら `docker compose down --rmi local` でイメージごと削除できます（Claude・GitHub のログイン情報も消す場合は `-v` を付ける）
- コンテナは一般ユーザー `dev`（UID 1000）で動きます。Linux でログインユーザーの UID が 1000 以外（`id -u` で確認）の場合、
  コンテナからリポジトリに書き込めないことがあります。その場合は `sudo chmod -R a+rwX .` などで書き込みを許可してください

---

## 4. （任意）コンテナの中から GitHub と連携する

コンテナの中でコミット・プッシュ・Issue / PR の操作を行うための設定です。git と GitHub CLI（`gh`）が入っている `claude` サービスで行います（`app` には入っていません）。
設定は Docker ボリューム `dev-config` に保存されるため、最初の 1 回だけで済みます。

1. コンテナのシェルを開く
   - VS Code でコンテナを開いている場合（[手順 6](#6-任意vs-code-でコンテナの中を開く)）は、VS Code のターミナルを使います
   - それ以外は、PC のターミナルで次を実行します
     ```bash
     docker compose run --rm claude bash
     ```
2. GitHub にログインする
   ```bash
   gh auth login
   ```
   - 「GitHub.com」→「HTTPS」→「Login with a web browser」の順に選びます
   - 表示された 8 桁のコードを控え、表示された URL を PC のブラウザで開いて入力します
   - 「Authenticate Git with your GitHub credentials?」と聞かれたら Yes で構いません
     （イメージ側でも、github.com へのプッシュに gh のログイン情報を使うよう設定済みです）
3. コミットに使う名前とメールアドレスを設定する
   ```bash
   git config --global user.name  "GitHub のユーザー名"
   git config --global user.email "GitHub に登録したメールアドレス（または noreply アドレス）"
   ```
   - PC の git の設定は引き継がれません。VS Code は PC の設定を `~/.gitconfig` にコピーしますが、このコンテナの git は `dev-config` ボリューム内の設定を読むためです
4. 連携できたか確認する
   ```bash
   gh auth status              # ログイン中のアカウントが表示される
   gh issue list               # Issue の一覧を取得できる
   git config --global user.name   # 設定した名前が表示される
   ```

設定後は、`git push`・`gh issue view <番号>`・`gh pr create` などをコンテナの中でそのまま実行できます。

> **注意**
> - ログイン情報は暗号化されずに `dev-config` ボリュームに保存されます。共用の PC では使わないでください
> - 連携をやめるときは、コンテナの中で `gh auth logout` を実行します

---

## 5. （任意）Claude Code をコンテナの中で使う

`claude` サービスを使うと、Claude Code も PC に入れずに使え、**Issue の確認 → ブランチ作成 → 実装・テスト → コミット・プッシュ → PR 作成**までを
コンテナの中で完結できます（Issue 駆動開発）。

### 初回だけ行う設定
設定は Docker ボリュームに保存されるため、2 回目以降は不要です。

1. GitHub と連携する（[手順 4](#4-任意コンテナの中から-github-と連携する)）
2. Claude Code を起動してログインする
   ```bash
   docker compose run --rm claude
   ```
   - 起動後の案内に従ってログイン方法を選び、表示された URL を PC のブラウザで開いて認証し、表示されたコードをコンテナに貼り付けます
   - Claude のログイン情報と設定は Docker ボリューム `claude-config` に保存されます
   - API キーで使う場合は、リポジトリ直下に `.env` を作り、`ANTHROPIC_API_KEY=...` を書きます（API の従量課金になります。サブスクリプションでログインする場合は書かないでください）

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
> - `.env` を作った場合はコンテナにマウントされ、Claude から読める状態になります。Gemini の API キー・Webhook URL を書いていると、
>   確認なしで動かしているときに Claude が `python -m briefbot`（ドライランなし）を実行すると、実際に Discord に投稿されます
> - リポジトリの `.git` は PC とコンテナで共有しています。PC 側の git とコンテナ側の git を同時に操作しないでください
> - Claude Code の自動更新は無効にしています。新しいバージョンにするときは `docker compose build --no-cache claude` でイメージを作り直してください
>   （ログイン情報はボリュームにあるため消えません）

---

## 6. （任意）VS Code でコンテナの中を開く

VS Code の [Dev Containers](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers) 拡張機能を使うと、
画面は PC の VS Code のまま、ターミナル・Python・テスト・拡張機能をコンテナの中で動かせます。
設定は [`.devcontainer/devcontainer.json`](../.devcontainer/devcontainer.json) にあり、`claude` サービスのコンテナを使います。

### 拡張機能のインストール（初回のみ）

PC 側に必要なのは **Dev Containers** だけです。ほかの推奨拡張機能は、コンテナを開いたときにコンテナの中へ自動で入ります。

1. PC の VS Code でリポジトリのフォルダを開く
2. 拡張機能ビュー（`Ctrl+Shift+X` / `Cmd+Shift+X`）を開く
3. 検索ボックスに次のどちらかを入力する

   | 入力 | 表示される内容 |
   |---|---|
   | `@id:ms-vscode-remote.remote-containers` | Dev Containers だけ |
   | `@recommended` | 推奨する拡張機能の一覧（このリポジトリの推奨は「ワークスペースの推奨事項」に出る） |

4. **Dev Containers**（発行元: Microsoft）の「インストール」を選ぶ

コマンドで入れる場合は、PC のターミナルで `code --install-extension ms-vscode-remote.remote-containers` を実行します。

### 開き方

1. Docker を起動しておく（Windows / Mac では Docker Desktop）
   - コンテナは手順 3 で自動で作られるため、先に `docker compose` で起動しておく必要はありません
2. PC の VS Code でリポジトリのフォルダを開く
   - Docker をインストールする前から VS Code を開いていた場合は、先にすべてのウィンドウを閉じ、スタートメニューなどから起動し直します
3. コマンドパレット（`Ctrl+Shift+P` / `Cmd+Shift+P`）で「**Dev Containers: Reopen in Container**」を選ぶ
   - 初回はイメージの作成と拡張機能のインストールがあるため時間がかかります
   - 左下に「Dev Container: BriefBot」と表示されれば、コンテナの中です
4. VS Code のターミナルで `uv run pytest` を実行し、テストが通ることを確認する
5. GitHub との連携（[手順 4](#4-任意コンテナの中から-github-と連携する)）と Claude Code へのログイン（[手順 5](#5-任意claude-code-をコンテナの中で使う)）がまだなら、VS Code のターミナルで行う
   - すでにコンテナの中なので、`docker compose run` は不要です。Claude Code は `claude` で起動します

PC 側に戻るときは「**Dev Containers: Reopen Folder Locally**」を選びます。

### 「Dev Containers require Docker to run」と表示される場合

Docker が起動しているのに表示される場合は、VS Code が `docker` コマンドを見つけられていません。
Docker のインストール前から開いていた VS Code は、`docker` コマンドの場所（PATH）を読み込めていないためです。

1. VS Code のウィンドウをすべて閉じ、スタートメニューなどから起動し直す（「ウィンドウの再読み込み」や、以前から開いているターミナルでの `code .` では直りません）
2. VS Code のターミナルで `docker version` を実行し、`Server` の情報が表示されることを確認する
3. 直らない場合は、PC からサインアウトして入り直す
4. それでも直らない場合は、VS Code の設定 `dev.containers.dockerPath` に `docker` コマンドのフルパスを指定する
   - Windows では、新しく開いた PowerShell の `(Get-Command docker).Source` で確認できます

### 起動中のコンテナに接続する場合

`docker compose run --rm claude bash` などで起動したコンテナには、「**Dev Containers: Attach to Running Container...**」で接続し、`/app` を開きます。
`devcontainer.json` の拡張機能と設定は反映されず、元のシェルを `exit` すると接続も切れるため、普段は「Reopen in Container」を使ってください。
コンテナのシェルから `code .` で VS Code を開くことはできません。

### 補足

- ターミナルでは `uv run pytest` などをそのまま実行できます（`docker compose run` は不要）
- Python ファイルは保存時に `ruff` で整形されます
- `Dockerfile`・`compose.yaml`・`devcontainer.json`・依存パッケージを変えたとき、`.env` を作成・変更したときは、「**Dev Containers: Rebuild Container**」で作り直します
- 推奨する拡張機能を変えるときは、[`.vscode/extensions.json`](../.vscode/extensions.json) と `devcontainer.json` の `extensions` の両方を直します

---

## 7. （例外）ローカルで BriefBot 本体を動かす

通常の開発では不要です。GitHub Actions のドライランでは調べられない問題を、手元で再現したいときだけ行います。
**ドライランでも Gemini API を呼び出し、無料枠を消費します。**

1. `.env.example` をコピーして `.env` を作り、`GEMINI_API_KEY` だけを記入する（`.env` はコミットされません。取得方法は [SETUP.md の手順 1](SETUP.md#1-gemini-api-キーの取得)）
   - Webhook URL は空のままにします（書くと、`--dry-run` を付け忘れたときに実際に投稿されます）
2. ドライランを実行する（Discord に投稿せず、通知履歴も更新しない）
   ```bash
   docker compose run --rm app uv run python -m briefbot --dry-run
   ```
   - オプションの一覧は [BACKEND.md の「CLI」](BACKEND.md#cli) を参照してください
3. 終わったら `.env` の `GEMINI_API_KEY` を消す
