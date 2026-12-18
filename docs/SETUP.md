# セットアップ手順書（人が行う作業）

BriefBot を動かすために、人の手で行う必要がある最低限の作業をまとめます。
所要時間の目安: 15〜20 分

| # | 作業 | 必要なもの |
|---|---|---|
| 1 | Gemini API キーの取得 | Google アカウント |
| 2 | Discord チャンネルと Webhook の作成 | Discord サーバーの管理権限 |
| 3 | GitHub Secrets の登録 | リポジトリの管理権限 |
| 4 | 動作確認（ドライラン → 本番） | — |
| 5 | （任意）ローカル実行の準備 | Docker（推奨）または uv |

---

## 1. Gemini API キーの取得

1. [Google AI Studio の API キー画面](https://aistudio.google.com/apikey) を開き、Google アカウントでログインする
2. 「API キーを作成」をクリックし、表示されたキーをコピーする
3. キーは手順 3 で使うので、安全な場所に一時的に控えておく

> **注意**
> - 無料枠の範囲で利用します。課金（請求先アカウント）の設定は不要です
> - 無料枠では、送信した内容が Google のサービス改善に利用される場合があります（公開ニュースのみを送るため問題ない想定です）
> - キーは他人に見せない・コミットしないでください

---

## 2. Discord チャンネルと Webhook の作成

### 2-1. チャンネルを 4 つ作成する
通知先のサーバーに、以下のテキストチャンネルを作成します（チャンネル名は自由）。

| ジャンル | チャンネル名の例 | 対応する Secret 名 |
|---|---|---|
| IT・ITエンジニア・脆弱性 | `#it-security` | `DISCORD_WEBHOOK_IT_SECURITY` |
| 言語・フレームワーク | `#lang-framework` | `DISCORD_WEBHOOK_LANG_FRAMEWORK` |
| 経済 | `#economy` | `DISCORD_WEBHOOK_ECONOMY` |
| 政治・国内・国際 | `#society` | `DISCORD_WEBHOOK_SOCIETY` |

### 2-2. 各チャンネルに Webhook を作成する
チャンネルごとに以下を繰り返します。

1. チャンネル名の右の ⚙（チャンネルの編集）をクリック
2. 「連携サービス」→「ウェブフック」→「新しいウェブフック」
3. 名前を `BriefBot` などに変更し、アイコンをクリックして [`assets/icon/briefbot-icon-512.png`](../assets/icon/briefbot-icon-512.png) をアップロード（任意）
4. 「ウェブフック URL をコピー」をクリックし、上の表の Secret 名とセットで控える

> **注意**: Webhook URL を知っている人は誰でもそのチャンネルに投稿できます。外部に漏らさないでください。
> 漏れた場合は同じ画面で Webhook を削除し、作り直してください。

---

## 3. GitHub Secrets の登録

1. GitHub でリポジトリ（BriefBot）を開く
2. 「Settings」→「Secrets and variables」→「Actions」
3. 「New repository secret」から以下の 5 つを登録する

| Name | Secret（値） |
|---|---|
| `GEMINI_API_KEY` | 手順 1 の API キー |
| `DISCORD_WEBHOOK_IT_SECURITY` | 手順 2 の Webhook URL |
| `DISCORD_WEBHOOK_LANG_FRAMEWORK` | 〃 |
| `DISCORD_WEBHOOK_ECONOMY` | 〃 |
| `DISCORD_WEBHOOK_SOCIETY` | 〃 |

<details>
<summary>コマンドで登録する場合（GitHub CLI）</summary>

```bash
gh secret set GEMINI_API_KEY
gh secret set DISCORD_WEBHOOK_IT_SECURITY
gh secret set DISCORD_WEBHOOK_LANG_FRAMEWORK
gh secret set DISCORD_WEBHOOK_ECONOMY
gh secret set DISCORD_WEBHOOK_SOCIETY
```
それぞれ実行すると値の入力を求められるので、貼り付けて Enter。
</details>

---

## 4. 動作確認

> 実装（`.github/workflows/news-digest.yml`）が main ブランチにマージされた後に行います。

1. リポジトリの「Actions」タブ →「news-digest」ワークフローを選択
2. 「Run workflow」→ **`dry_run` にチェック**して実行
3. 「Run news digest」ステップのログに投稿予定の内容（`===== [ドライラン] …` の行）が出力され、ジョブが成功（緑）になることを確認
   - ドライランでも Gemini API は呼び出します（無料枠を消費します）。Discord への投稿と通知履歴の保存は行いません
   - 収集ウィンドウ（直近 12 時間）に重要なニュースがない場合は、何も出力されないこともあります
4. 問題なければ、`dry_run` のチェックを**外して**もう一度実行し、Discord の 4 チャンネルに投稿されることを確認

以降は毎日 JST 5:37 / 17:37 に自動実行され、6:00 / 18:00 ごろに届きます（GitHub 側の混雑により数分〜数十分前後することがあります）。

### 通知履歴（重複通知の防止）について
同じ記事・同じ出来事が 1 日のうちに二重に届かないよう、直近 24 時間に通知した記事の履歴（`.briefbot/history.json`）を
GitHub Actions のキャッシュで実行間に引き継ぎます。**人が行う設定はありません。**

- 実行の最初に最新の履歴を復元し（「Restore notification history」）、最後に新しいキーで保存します（「Save notification history」）
- 一部のジャンルの投稿が失敗した実行でも、投稿に成功した記事の履歴は保存します。ドライランでは保存しません
- 履歴は「Actions」タブ左メニューの「Caches」に `briefbot-history-…` として表示されます。古いものは GitHub が自動で削除します
- キャッシュが消えた場合（初回、7 日間実行されなかった場合など）は履歴なしで動作します。
  その回だけ、直前の回と同じニュースが再通知されることがあります

### 失敗したとき
- ジョブが失敗するとリポジトリ所有者に GitHub からメール通知が届きます
- 「Actions」タブで該当の実行を開き、ログの最後に出るサマリー（エラー件数・内容）を確認してください

| よくある原因 | 対処 |
|---|---|
| 終了コード 2（設定エラー） | `config/*.yaml` の記述ミス（ログにファイル名と項目が出ます）、または `GEMINI_API_KEY` 未登録 |
| 特定ジャンルだけ投稿されない（警告のみ） | 該当の Webhook Secret の登録漏れ |
| 特定ジャンルの投稿が失敗する（終了コード 1） | Webhook URL の誤り、または Webhook が削除されている |
| すべてのフィードの取得に失敗（終了コード 1） | ネットワーク障害など。次回の実行で回復するか確認 |
| Gemini の 429 エラーが続く | 無料枠の上限。`config/settings.yaml` の `batch_size` を増やす / `min_interval_seconds` を延ばす |
| 採点で `APITimeoutError` が続く | 1 回に送る記事が多く、応答が `request_timeout_seconds` に間に合わない状態。`config/settings.yaml` の `batch_size` を減らす |
| 「フォールバック先を使いました」警告（終了コード 0） | 主モデルが混雑（503）や 1 日の上限で使えず、`fallback_models` の下位モデルで処理した状態。通知は届いている。頻発するなら `model` の見直しを検討 |
| 「1 日あたりの利用上限に達した」エラー（終了コード 1） | `fallback_models` を含むすべてのモデルで無料枠の 1 日のリクエスト数を使い切った状態。日本時間 17:00（太平洋時間 0 時）に回復するので、それ以降に「Run workflow」から再実行する。失敗した実行の「Re-run」は当時のコミットで動く点に注意 |
| Gemini の 503（high demand）が続く | Gemini 側の混雑。主モデルで `retries_before_fallback` 回再試行した後、自動で `fallback_models` のモデルへ切り替える。すべてのモデルで失敗する場合は `fallback_models` に別のモデルを追加する |
| 「残りのバッチの後に再送します」→「再送で採点できました」警告（終了コード 0） | 採点の一時的な失敗から、全バッチの後の再送（`rescore_wait_seconds` 秒待機）で回復した状態。通知は届いている |
| 「採点に再送でも失敗したため、このバッチの記事を除外しました」エラー（終了コード 1） | 再送しても Gemini の混雑が続いた状態。一部の記事が処理されていないため、該当ジャンルの見出しに「⚠️ システムエラーのため一部の記事を取得できませんでした」と付く。`rescore_wait_seconds` を延ばすと回復しやすくなる（`time_budget_seconds` の範囲内） |

---

## 5. （任意）ローカル実行の準備

PC に Python や uv を入れずに済む **Docker（5-A、推奨）** と、PC に uv を入れる **5-B** のどちらかで準備します。
どちらの場合も、先にリポジトリ直下で `.env.example` をコピーして `.env` を作り、手順 1・2 の値を記入します（`.env` はコミットされません）。

### 5-A. Docker で動かす（推奨）

Python 3.14・uv・依存パッケージはすべてコンテナの中に入るため、PC の環境を汚さず、PC ごとの差も出ません。

1. [Docker Desktop](https://docs.docker.com/get-started/get-docker/)（Windows / Mac）または Docker Engine + Compose プラグイン（Linux）をインストール
2. リポジトリ直下で以下を実行
   ```bash
   docker compose build                                           # 初回と、依存パッケージを変えたときだけ
   docker compose run --rm app                                    # ドライラン（Discord に投稿しない）
   docker compose run --rm app uv run python -m briefbot          # 実際に投稿
   docker compose run --rm app uv run pytest                      # テスト
   docker compose run --rm app uv run ruff check .                # Lint
   docker compose run --rm app uv run ruff format .               # Format
   docker compose run --rm app uv run mypy src                    # 型チェック
   ```
   - リポジトリのフォルダをコンテナの `/app` にマウントしているので、コードや `config/` の編集はイメージを作り直さずに反映されます
   - 仮想環境はコンテナ内の `/opt/venv` にあり、PC 側に `.venv` は作られません
   - `pyproject.toml` / `uv.lock` を変えたら `docker compose build` をやり直してください
   - 不要になったら `docker compose down --rmi local` でイメージごと削除できます（Claude・GitHub のログイン情報も消す場合は `-v` を付ける）
   - コンテナは一般ユーザー `dev`（UID 1000）で動きます。Linux でログインユーザーの UID が 1000 以外（`id -u` で確認）の場合、
     コンテナからリポジトリに書き込めないことがあります。その場合は `sudo chmod -R a+rwX .` などで書き込みを許可してください

#### Claude Code をコンテナの中で使う（任意）

`claude` サービスは、`app` と同じ Python 環境に Claude Code・git・GitHub CLI（`gh`）を加えたコンテナです。
Claude Code も PC に入れずに使え、**Issue の確認 → ブランチ作成 → 実装・テスト → コミット・プッシュ → PR 作成**までを
コンテナの中で完結できます（Issue 駆動開発）。

**初回だけ行う設定**（設定は Docker ボリュームに保存されるため、2 回目以降は不要です）

1. イメージを作る
   ```bash
   docker compose build
   ```
2. コンテナのシェルに入り、GitHub へのログインと git のユーザー設定を行う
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
3. Claude Code を起動してログインする
   ```bash
   docker compose run --rm claude
   ```
   - 起動後の案内に従ってログイン方法を選び、表示された URL を PC のブラウザで開いて認証し、表示されたコードをコンテナに貼り付けます
   - Claude のログイン情報と設定は Docker ボリューム `claude-config` に保存されます
   - API キーで使う場合は、`.env` に `ANTHROPIC_API_KEY=...` を追記します（API の従量課金になります。サブスクリプションでログインする場合は書かないでください）

**普段の使い方**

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

### 5-B. PC に uv を入れて動かす

1. [uv をインストール](https://docs.astral.sh/uv/getting-started/installation/)
2. 以下を実行
   ```bash
   uv sync
   uv run python -m briefbot --dry-run   # Discord に投稿せず内容を確認
   uv run python -m briefbot             # 実際に投稿
   ```
   - ローカルでは通知履歴を `.briefbot/history.json` に保存します（コミットされません）。消すと履歴なしの状態に戻ります
   - その他のオプション: `--config-dir DIR`（設定ディレクトリ）、`--window-hours N`（収集ウィンドウ）、`--log-level DEBUG`

---

## 運用: 追跡する言語・フレームワークを変更する

`config/topics.yaml` を編集して main にコミットするだけで、次回実行から反映されます。

```yaml
  - name: Go                       # 追加例
    keywords: [Go, Golang]
    feeds: ["https://go.dev/blog/feed.atom"]
    github: golang/go             # 任意: リリース情報を自動収集
    zenn: go                      # 任意: community_feeds 有効時のみ使用
    qiita: go
```
一時的に止めたい場合は `enabled: false` を追加します。

---

## 運用: 自動で動く保守の仕組み

| ワークフロー / 設定 | タイミング | 内容 | 人が行うこと |
|---|---|---|---|
| Dependabot（`.github/dependabot.yml`） | 毎週月曜 9:00 / 脆弱性の公開時 | Python パッケージ・GitHub Actions・Docker イメージ（ベースイメージと uv）の更新 PR を作成 | CI が緑なら PR をマージ |
| `security`（`.github/workflows/security.yml`） | 毎週月曜 9:00 | pip-audit で依存パッケージの既知の脆弱性を確認、Python 3.14 のサポート期限を確認 | 失敗メールが来たら Dependabot の PR をマージ、または該当パッケージを更新 |
| CodeQL（GitHub の Code scanning） | push / PR / 毎週 | 自分たちのコードの脆弱性を静的解析 | 「Security」タブにアラートが出たら確認 |
| `keepalive`（`.github/workflows/keepalive.yml`） | 毎月 1 日 9:00 | 定期実行が 60 日で無効になるのを防ぐため、ワークフローを有効化し直す | なし |

- Python 本体の脆弱性修正は、uv が実行ごとに 3.14 系の最新パッチ版を使うため自動で反映されます
- Python 3.14 のサポート終了が 180 日以内に近づくと `security` が警告を出します。そのときは `.python-version` と `pyproject.toml` の `requires-python` を新しいバージョンに更新してください
- 定期実行が無効になってしまった場合は、「Actions」タブで該当ワークフローを開き「Enable workflow」を押してください
