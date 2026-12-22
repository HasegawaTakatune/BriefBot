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

## ドキュメント
| ドキュメント | 内容 |
|---|---|
| [docs/SETUP.md](docs/SETUP.md) | システム稼働のためのセットアップ手順（Gemini API キー・Discord Webhook・GitHub Secrets・動作確認）と稼働後の運用 |
| [docs/DOCKER.md](docs/DOCKER.md) | Docker 環境のセットアップ手順（コンテナでの実行・テスト、コンテナ内での Claude Code の利用） |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | アーキテクチャ（システム構成・環境・言語・使用ツール・モジュール構成・品質を保つためのルール） |
| [docs/BACKEND.md](docs/BACKEND.md) | バックエンド仕様（GitHub Actions での実行・処理の流れ・Gemini API の呼び出しとエラー処理） |
| [docs/FRONTEND.md](docs/FRONTEND.md) | フロントエンド仕様（Discord への投稿内容・メッセージの組み立て・投稿時の挙動・ドライラン） |
| [docs/SECURITY.md](docs/SECURITY.md) | セキュリティ対策（秘密情報の管理・ログのマスク・入出力の安全対策・Actions の権限・脆弱性の検出） |
| [docs/CICD.md](docs/CICD.md) | CI/CD（CI の品質チェック・セキュリティチェック・本番実行・Dependabot などの保守の自動化） |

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
Webhook の Secret が未登録のジャンルは、投稿をスキップして警告を出します（エラーにはなりません）。

## 設定（`config/`）
| ファイル | 内容 |
|---|---|
| `settings.yaml` | 収集ウィンドウ、Gemini のモデル・バッチサイズ・呼び出し間隔、選定条件（閾値・上限）、通知履歴のパスと保持時間 |
| `genres.yaml` | 4 ジャンルの定義、Webhook URL の環境変数名、ジャンル別の選定条件の上書き |
| `feeds.yaml` | 収集するフィード（固定ジャンル または `auto`＝Gemini がジャンルを判定） |
| `topics.yaml` | 追跡する言語・フレームワーク・ゲームエンジン・OS など（キーワード・公式フィード・GitHub リポジトリ） |

## 開発
Kiro スタイルのスペック駆動開発を採用しています。詳細は [CLAUDE.md](CLAUDE.md) と `.kiro/` を参照してください。

```
.kiro/steering/   プロジェクト全体の前提（product / tech / structure）
.kiro/specs/      機能ごとのスペック（requirements → design → tasks）
.kiro/templates/  スペック文書テンプレート
.claude/commands/ Claude Code 用スラッシュコマンド（/spec-init など）
```

## ライセンス

[MIT License](LICENSE)
