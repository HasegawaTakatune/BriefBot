---
inclusion: always
---

# Project Structure

```
BriefBot/
├── .github/workflows/    # GitHub Actions（定期実行）
├── .kiro/
│   ├── steering/         # プロジェクト全体の前提知識
│   ├── specs/            # 機能ごとのスペック
│   ├── templates/        # スペック文書テンプレート
│   └── hooks/            # Kiro エージェントフック
├── .claude/commands/     # Claude Code 用スペック駆動コマンド
├── config/               # フィード一覧・ジャンル定義などの設定ファイル
├── src/briefbot/         # アプリケーションコード
│   └── __main__.py       # エントリーポイント
├── tests/                # pytest（src と同じ構成でミラー）
│   └── fixtures/         # テスト用 RSS・API レスポンス
├── Dockerfile            # ローカル開発・実行用イメージ
├── compose.yaml          # ローカル開発用（app: 実行・テスト / claude: Claude Code・git・gh 入り）
├── pyproject.toml
└── .env.example
```

src/briefbot/ 内のモジュール分割は設計フェーズ（design.md）で決定する。

## 命名規則
- スペックディレクトリ: `.kiro/specs/<feature-name>/`（kebab-case）
- Python モジュール・関数・変数: `snake_case`
- クラス: `PascalCase`
- 定数: `UPPER_SNAKE_CASE`
- テストファイル: `tests/test_<module>.py`
