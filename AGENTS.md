# VibeTrace Agent & Contributor Guide

This document lists the exact local verification commands enforced by `.github/workflows/ci.yml` so contributors and coding agents can reproduce CI checks locally before pushing.

## Prerequisites

- **Python**: 3.11+ managed via [`uv`](https://docs.astral.sh/uv/)
- **Rust**: stable toolchain (`cargo`, `rustfmt`, `clippy`) for the native `vibetrace-core` extension
- **Bun**: used for `src/web` dependencies, builds, and Playwright E2E tests
- **Biome**: used for formatting and linting `src/web` and `extensions/vscode`

## Web Frontend (`src/web`) — Build & Playwright E2E

These commands mirror the `web` job in `.github/workflows/ci.yml`.

### 1. Provision Backend & Native Rust Core

The Playwright E2E suite starts `uv run python -m vibetrace.server_api` alongside Vite (`bun run dev --port 5173`). Ensure the Python environment, native Rust extension, and local index are up to date from the repository root:

```bash
uv sync
./scripts/build_source.sh
uv run vibetrace index
```

### 2. Install Web Dependencies (Frozen Lockfile)

```bash
cd src/web
bun install --frozen-lockfile
```

### 3. Install Playwright Chromium (First Run)

```bash
cd src/web
bun x playwright install --with-deps chromium
```

By default, `src/web/playwright.config.ts` uses Playwright's managed Chromium. To use a local Chrome/Chromium binary instead, set `PLAYWRIGHT_CHROME_PATH`:

```bash
PLAYWRIGHT_CHROME_PATH=/usr/bin/google-chrome bun run test:e2e
```

### 4. Typecheck & Production Build

```bash
cd src/web
bun run build
```

This runs `tsc -b && vite build`.

### 5. Run Playwright E2E Tests

```bash
cd src/web
bun run test:e2e
```

This executes all E2E suites in `src/web/e2e/` (`accessibility.spec.ts`, `map-room.spec.ts`, and `security-card.spec.ts`). Failure screenshots and reports are written to `src/web/test-results/` and `src/web/playwright-report/` (both gitignored).

## Linting, Formatting, and Backend Tests

These commands mirror the `lint` and `test` jobs in `.github/workflows/ci.yml` (run from the repository root):

```bash
# Python lint, format, and typecheck
uv sync --all-groups --all-extras
uv run ruff check .
uv run ruff format --check .
uv run pyright

# Rust format, clippy, and unit tests
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace

# Web & VS Code extension lint/format
biome check src/web extensions/vscode

# Python test suite
uv run python -m pytest --benchmark-disable
```
