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
| [docs/CONFIG.md](docs/CONFIG.md) | 設定リファレンス（`config/*.yaml` の全項目・既定値・制約、フィードや追跡対象の追加手順） |
| [docs/DATA.md](docs/DATA.md) | データ仕様（通知履歴ファイル、Gemini とやり取りするデータ、Discord へのペイロード） |
| [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) | 開発への参加手順（ブランチ名・コミットメッセージ・PR の流れ・スペック駆動開発の使い分け） |

## 処理の概要
RSS で記事を集め → 同じ記事・通知済みの記事を除き → Gemini で採点（ジャンル・重要度）→ 重要な記事を同じ出来事ごとにまとめて日本語で要約し → ジャンル別の Discord チャンネルに投稿します。
各段階の詳しい挙動・終了コードは [docs/BACKEND.md](docs/BACKEND.md)、Discord への投稿内容は [docs/FRONTEND.md](docs/FRONTEND.md) を参照してください。

## 設定
フィード・追跡する技術・ジャンル・重要度の閾値・Gemini のモデルなどは、コードを変えずに `config/*.yaml` で変更できます。
全項目は [docs/CONFIG.md](docs/CONFIG.md) を参照してください。

## 開発
Kiro スタイルのスペック駆動開発を採用しています。詳細は [CLAUDE.md](CLAUDE.md) と `.kiro/` を参照してください。

```
.kiro/steering/   プロジェクト全体の前提（product / tech / structure）
.kiro/specs/      機能ごとのスペック（requirements → design → tasks）
.kiro/settings/   Kiro の設定（スペック・steering 文書のテンプレート）
.claude/skills/   Claude Code 用 Kiro スキル（/kiro-spec-init など）
```

## ライセンス

[MIT License](LICENSE)
