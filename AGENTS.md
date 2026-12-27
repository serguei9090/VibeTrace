# Repository Guidelines

## Web & VS Code Extension Linting (Biome)

This repository pins `@biomejs/biome` to `2.4.15` across `src/web/package.json`, `biome.json`, `lefthook.yml`, and `.github/workflows/ci.yml`.

### Prerequisite

Install web dependencies before running local lint commands or committing changes with `lefthook` (the `web-lint` pre-commit hook invokes `src/web/node_modules/.bin/biome`):

```bash
bun install --cwd src/web
```

### Lint Commands

- **Non-mutating check (web app):**
  ```bash
  bun run --cwd src/web lint:check
  ```
- **Auto-fix formatting and lint issues (web app):**
  ```bash
  bun run --cwd src/web lint
  ```
- **Full CI-parity check (web app + VS Code extension):**
  ```bash
  src/web/node_modules/.bin/biome check src/web extensions/vscode
  ```
