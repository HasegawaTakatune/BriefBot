# syntax=docker/dockerfile:1
# BriefBot の開発・実行用イメージ。PC に Python や uv を入れずに、コンテナの中で同じ環境を使う。
# 使い方は docs/SETUP.md の「5-A. Docker で動かす」を参照。
#
# ステージ（compose.yaml の target で選ぶ）
# - app:    BriefBot の実行・テスト用（Python 3.12 + uv + 依存パッケージ）
# - claude: app に Claude Code と git を加えた、AI 開発用

# ==========================================================================================
FROM python:3.12-slim AS app
# Python のマイナーバージョンは .python-version / pyproject.toml の requires-python（3.12）と揃える

# uv はバージョンを固定する（Dependabot の docker 更新で上がる）
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /uvx /usr/local/bin/

# - UV_PROJECT_ENVIRONMENT: 仮想環境はソースの外に置く。ソースをバインドマウントしても消えず、
#   ホストの .venv とも混ざらない
# - UV_PYTHON_DOWNLOADS: uv にイメージ内の Python を使わせ、別の Python をダウンロードさせない
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

# root ではなく一般ユーザー dev（UID 1000）で動かす
# - コンテナが作ったファイル（.briefbot/ やキャッシュ）が PC 側で root 所有にならない
#   （Linux の多くの環境では、最初のログインユーザーの UID が 1000）
# - Claude Code の --dangerously-skip-permissions は root では使えない
RUN useradd --create-home --uid 1000 --shell /bin/bash dev \
    && mkdir -p /opt/venv /app \
    && chown dev:dev /opt/venv /app
USER dev
WORKDIR /app

# 依存パッケージだけを先に入れて、ソース変更時もこの層のキャッシュを使えるようにする
COPY --chown=dev:dev pyproject.toml uv.lock .python-version README.md ./
RUN --mount=type=cache,target=/home/dev/.cache/uv,uid=1000,gid=1000 \
    uv sync --frozen --no-install-project

COPY --chown=dev:dev . .
RUN --mount=type=cache,target=/home/dev/.cache/uv,uid=1000,gid=1000 \
    uv sync --frozen

# 既定はドライラン（Discord に投稿しない）。実際に投稿するときは --dry-run を外したコマンドを渡す
CMD ["uv", "run", "--frozen", "python", "-m", "briefbot", "--dry-run"]

# ==========================================================================================
FROM app AS claude

USER root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
# - git: Claude Code が差分・履歴を見るため
# - safe.directory: Windows / Mac からマウントしたフォルダは所有者が dev と異なり、
#   git が「dubious ownership」で拒否するため許可しておく
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory /app

USER dev
# - CLAUDE_CONFIG_DIR: ログイン情報・設定をすべてこのフォルダに置く（compose.yaml でボリュームに保存する）
# - DISABLE_AUTOUPDATER: 更新はイメージの作り直しで行う（コンテナ内の自動更新は次回起動時に消えるため）
ENV CLAUDE_CONFIG_DIR=/home/dev/.claude \
    DISABLE_AUTOUPDATER=1 \
    PATH="/home/dev/.local/bin:${PATH}"

# Claude Code のバージョン（stable / latest / 1.2.3 の形式）。
# 更新するときは `docker compose build --no-cache claude` で作り直す
ARG CLAUDE_CODE_VERSION=stable
RUN mkdir -p "${CLAUDE_CONFIG_DIR}" \
    && curl -fsSL https://claude.ai/install.sh | bash -s "${CLAUDE_CODE_VERSION}" \
    && claude --version

CMD ["claude"]
