# Agent Atlas Design

Status: Approved (Approach A)

## Goals

Improve AI agent cold-start navigation and trust on large repositories with **zero new dependencies**, while exposing REST and edge contracts that Map Room 2.0 can consume later without backend rework.

## 1. Community Clustering & Architectural Report (`vibetrace report`)

- **Service:** `src/vibetrace/services/architecture_report_service.py`
- **Algorithm:** Pure-Python deterministic Louvain modularity clustering over internal `nodes` and `edges` from `IndexerDB` (undirected weighted links, deterministic tie-breaking by node ID, excluding anonymous/external-only nodes).
- **Outputs (`ArchitectureReport` Pydantic V2 model):**
  - `communities`: emergent clusters with `id`, `label` (dominant directory/module prefix), `node_count`, `top_symbols`, and `internal_edge_ratio`.
  - `god_nodes`: top-N symbols by total degree (`fan_in`, `fan_out`, `total_degree`, `community_id`, `file_path`, `start_line`).
  - `bridges`: top-N cross-community edges (`from_symbol`, `to_symbol`, `from_community`, `to_community`, `relation_type`, `confidence`) plus linked doc-to-symbol bridges when `doc_symbol_links` has rows.
- **Surfaces:**
  - CLI: `vibetrace report [--json] [--top N] [--write PATH] [--no-sync]` (compact `<1.5 KB` Markdown briefing by default).
  - MCP: `vibetrace_architecture_report`
  - REST: `GET /api/report?top=10`

## 2. End-to-End 3-Tier Edge Provenance

Reuses the existing `edges.confidence` column (`TEXT DEFAULT 'exact'`) with no schema migration:

- `exact`: deterministic AST or LSP-verified target.
- `inferred`: module-level or external fallback.
- `ambiguous`: multi-candidate heuristic or dynamic call resolution.

Propagate `confidence` consistently across `diagnose`, `trace`, `guard`, `bundle`, MCP formatters, and `/api/graph` edge payloads.

## 3. Token-Savings Telemetry

- **Helper:** `src/vibetrace/services/token_telemetry.py` using `chars // 4` estimation.
- Computes `raw_tokens`, `returned_tokens`, `saved_pct`, `reduction_factor`, and `raw_files_count`.
- Attached to `bundle`, `slice`, and `diagnose` CLI/JSON/MCP outputs, with a 1-line Markdown/text footer (e.g., `Token savings: ~86% (7.2x fewer tokens vs 4 raw files)`).

## Non-Goals

- Static wiki/GraphML/Obsidian exports (`--wiki`, `--graphml`, `--obsidian`) are deferred.
- Map Room 2.0 frontend styling/panels are deferred (backend contracts are prepared here).
