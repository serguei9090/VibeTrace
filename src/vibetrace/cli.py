"""Unified VibeTrace CLI for AI Agents and Developers."""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Callable

from vibetrace.cli_config import register_config_parser
from vibetrace.cli_project import register_project_parser


def _lazy_cmd(module_name: str, func_name: str) -> Callable[[argparse.Namespace], int]:
    """Defer importing heavy CLI handler modules until the selected command runs."""

    def _dispatch(args: argparse.Namespace) -> int:
        mod = importlib.import_module(module_name)
        return int(getattr(mod, func_name)(args))

    _dispatch.__name__ = func_name
    return _dispatch


TOP_LEVEL_COMMAND_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Setup & Workspace", ("init", "index", "config", "hooks", "tools", "project")),
    (
        "Search & Navigation",
        ("search", "summary", "slice", "references", "trace", "call-tree", "call-stack"),
    ),
    ("Dependencies & Impact", ("impact", "dependencies", "deps", "dead-code", "report")),
    (
        "Pre-Flight Safety, Quality & Audits",
        ("guard", "diagnose", "review", "audit", "test"),
    ),
    ("Docs, Agents & Servers", ("bundle", "docs", "skill", "serve", "mcp")),
)


class _GroupedSubcommandsHelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Render top-level subcommands grouped by workflow category."""

    def _format_action(self, action: argparse.Action) -> str:
        if (
            isinstance(action, argparse._SubParsersAction)
            and getattr(action, "dest", None) == "command"
        ):
            by_name = {sa.dest: sa.help or "" for sa in action._get_subactions()}
            width = max((len(name) for name in by_name), default=12) + 2
            seen: set[str] = set()
            lines: list[str] = []
            for heading, cmd_names in TOP_LEVEL_COMMAND_GROUPS:
                present = [name for name in cmd_names if name in by_name]
                if not present:
                    continue
                if lines:
                    lines.append("")
                lines.append(f"  {heading}:")
                for name in present:
                    seen.add(name)
                    lines.append(f"    {name:<{width}}{by_name[name]}")
            remaining = [name for name in by_name if name not in seen]
            if remaining:
                if lines:
                    lines.append("")
                lines.append("  Other Commands:")
                for name in remaining:
                    lines.append(f"    {name:<{width}}{by_name[name]}")
            return "\n".join(lines) + "\n"
        return super()._format_action(action)


def build_parser() -> argparse.ArgumentParser:
    epilog = """
examples:
  vibetrace init                        # Initialize workspace config, skill, and local index
  vibetrace search "upsert_node"        # Hybrid search across AST, FTS5, and vectors
  vibetrace guard upsert_node           # Check incoming callers before editing a symbol
  vibetrace impact src/vibetrace/db.py  # Compute 3-level blast radius for a file
  vibetrace bundle "add auth token"     # Pack docs, code slice, caller guard, and tests
"""
    parser = argparse.ArgumentParser(
        prog="vibetrace",
        description="VibeTrace Code Intelligence CLI (AST + FTS5 BM25 + EmbeddingGemma 2)",
        epilog=epilog,
        formatter_class=_GroupedSubcommandsHelpFormatter,
    )
    parser.add_argument("--root", default=None, help="Project root path override")
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Disable Lazy JIT auto-sync (skip checking uncommitted file changes)",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output for machine parsing")
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=False,
        help="Enable verbose step-by-step diagnostic logging and tracebacks",
    )
    sub = parser.add_subparsers(
        dest="command", required=True, title="commands", metavar="<command>"
    )

    # index
    p_idx = sub.add_parser(
        "index",
        help="Index repository AST, FTS5, and optional embeddings",
        description=(
            "Extract code symbols, references, framework routes, and generate search indices."
        ),
    )
    p_idx.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Directory or file path to index (default: current directory)",
    )
    embed_group = p_idx.add_mutually_exclusive_group()
    embed_group.add_argument(
        "--embed",
        dest="embed",
        action="store_true",
        default=None,
        help="Force compute EmbeddingGemma 2 256d Matryoshka vectors",
    )
    embed_group.add_argument(
        "--no-embed",
        dest="embed",
        action="store_false",
        default=None,
        help="Disable vector embedding calculation regardless of configuration",
    )
    p_idx.add_argument(
        "--device",
        choices=["gpu", "cpu"],
        default=None,
        help="Compute device for vector embeddings (gpu or cpu; overrides .vibetrace.toml)",
    )
    p_idx.add_argument(
        "--force",
        action="store_true",
        help="Force re-indexing all files (bypass Git-SHA delta cache)",
    )
    p_idx.add_argument(
        "--lsp",
        dest="lsp",
        action="store_true",
        default=True,
        help="Enable LSP hybrid bridge for dynamic types and re-exports (default)",
    )
    p_idx.add_argument(
        "--no-lsp",
        dest="lsp",
        action="store_false",
        help="Disable LSP hybrid bridge during indexing",
    )
    p_idx.add_argument(
        "--trust-repo",
        dest="trust_repo",
        action="store_true",
        default=False,
        help="Trust repository-local LSP binaries and .vibetrace.toml LSP executable overrides",
    )
    p_idx.add_argument(
        "--no-docs",
        action="store_true",
        default=False,
        help="Skip synchronizing local documentation catalogs",
    )
    p_idx.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Add glob pattern(s) to [indexer].exclude_patterns in .vibetrace.toml",
    )
    p_idx.add_argument(
        "--scip",
        type=str,
        default=None,
        help="Import external SCIP index file (.json or .scip dump)",
    )
    p_idx.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_idx.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_index"))

    # search
    p_search = sub.add_parser(
        "search",
        help="Hybrid RRF search across AST, FTS5, and vectors",
        description=(
            "Query codebase using 4-stream Reciprocal Rank Fusion with PageRank centrality boost."
        ),
    )
    p_search.add_argument("query", help="Search query symbol name or natural language intent")
    p_search.add_argument(
        "--limit", type=int, default=15, help="Maximum number of results to return (default: 15)"
    )
    p_search.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Pagination offset for signature search (default: 0)",
    )
    p_search.add_argument(
        "--sig",
        "--signature",
        dest="signature",
        action="store_true",
        default=False,
        help="Search function signatures by SQL pattern or substring",
    )
    p_search.add_argument(
        "--with-docs",
        "--docs",
        dest="with_docs",
        action="store_true",
        default=False,
        help="Include relevant documentation chunks alongside code symbols",
    )
    p_search.add_argument("--path", default=".", help="Project root directory path")
    p_search.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_search.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_search"))

    # trace
    p_trace = sub.add_parser(
        "trace",
        help="Bidirectional BFS execution tracepath between symbols",
        description=(
            "Find execution paths between two symbols (functions, methods, HTTP routes) "
            "with call-site lines."
        ),
    )
    p_trace.add_argument(
        "from_symbol",
        nargs="?",
        default=None,
        help="Source symbol name or HTTP route (e.g. 'GET /graph', 'main')",
    )
    p_trace.add_argument(
        "to_symbol",
        nargs="?",
        default=None,
        help="Target symbol name (e.g. 'IndexerDB.upsert_node')",
    )
    p_trace.add_argument("--saved", default=None, help="Execute a named saved architectural trace")
    p_trace.add_argument(
        "--save-as", default=None, help="Bookmark this trace under a persistent name"
    )
    p_trace.add_argument(
        "--list-saved", action="store_true", help="List all saved trace queries in this project"
    )
    p_trace.add_argument(
        "--delete-saved", default=None, help="Delete a saved architectural trace by name"
    )
    p_trace.add_argument(
        "--depth", type=int, default=None, help="Maximum BFS traversal depth in hops (default: 6)"
    )
    p_trace.add_argument(
        "--engine",
        choices=["bfs", "cte"],
        default="bfs",
        help="Path engine: 'bfs' (bidirectional BFS) or 'cte' (native SQLite CTE)",
    )
    p_trace.add_argument("--path", default=".", help="Project root directory path")
    p_trace.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_trace.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_trace"))

    # slice
    p_slice = sub.add_parser(
        "slice",
        help="Read exact symbol source lines and callee contracts",
        description=(
            "Surgically retrieve symbol source code without reading entire files, "
            "including direct outgoing callee contracts."
        ),
    )
    p_slice.add_argument("symbol", help="Target symbol name or ClassName.method_name")
    p_slice.add_argument(
        "--file",
        default=None,
        help="Optional relative file path to disambiguate identical symbol names",
    )
    p_slice.add_argument(
        "--no-callees",
        action="store_true",
        help="Omit outgoing callee contracts (source lines only)",
    )
    p_slice.add_argument(
        "--no-docs",
        action="store_true",
        help="Omit linked documentation chunks",
    )
    p_slice.add_argument(
        "--max-doc-tokens",
        type=int,
        default=300,
        help="Maximum total token budget for linked documentation specs (default: 300)",
    )
    p_slice.add_argument("--path", default=".", help="Project root directory path")
    p_slice.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_slice.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_slice"))

    # call-tree
    p_tree = sub.add_parser(
        "call-tree",
        help="Explore top-down execution call tree from an entry point",
        description=(
            "Generate recursive ASCII call hierarchy with exact call-site line numbers "
            "and cycle prevention."
        ),
    )
    p_tree.add_argument(
        "symbol", help="Root entry point symbol name (e.g., 'main', 'hybrid_search')"
    )
    p_tree.add_argument(
        "--depth", type=int, default=3, help="Maximum depth of recursive nested calls (default: 3)"
    )
    p_tree.add_argument(
        "--file", default=None, help="Optional relative file path to disambiguate symbol"
    )
    p_tree.add_argument("--path", default=".", help="Project root directory path")
    p_tree.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_tree.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_call_tree"))

    # call-stack
    p_stack = sub.add_parser(
        "call-stack",
        help="Explore incoming/outgoing call stack hierarchy for a symbol",
        description="Trace callers (incoming), callees (outgoing), or both up to N depth levels.",
    )
    p_stack.add_argument("symbol", help="Target symbol or function name")
    p_stack.add_argument(
        "--direction",
        choices=["up", "down", "both"],
        default="both",
        help="Traversal direction: up (callers), down (callees), or both (default: both)",
    )
    p_stack.add_argument(
        "--depth", type=int, default=3, help="Maximum traversal depth (default: 3)"
    )
    p_stack.add_argument(
        "--file", default=None, help="Optional relative file path to disambiguate symbol"
    )
    p_stack.add_argument(
        "--all-relations",
        action="store_true",
        default=False,
        help="Include non-executable AST relations (defines, imports, references)",
    )
    p_stack.add_argument("--path", default=".", help="Project root directory path")
    p_stack.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_stack.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_call_stack"))

    # impact
    p_impact = sub.add_parser(
        "impact",
        help="Compute 3-level blast radius for a file",
        description=(
            "Compute upstream blast radius: Level 1 (direct callers), "
            "Level 2 (indirect), Level 3 (deep)."
        ),
    )
    p_impact.add_argument("file_path", help="Relative or absolute file path to analyze")
    p_impact.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_impact.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_impact"))

    # summary
    p_sum = sub.add_parser(
        "summary",
        help="Get structural outline of a file or a token-budgeted repo map",
        description=(
            "Extract all functions, classes, methods, signatures, "
            "or generate a PageRank centrality repo map within a token budget."
        ),
    )
    p_sum.add_argument(
        "file_path",
        nargs="?",
        default=".",
        help="File or directory path to summarize (default: . for full repo map)",
    )
    p_sum.add_argument(
        "--budget",
        type=int,
        default=None,
        help="Maximum token budget for PageRank centrality-ranked repo map (e.g. 512, 1024, 2048)",
    )
    p_sum.add_argument(
        "--limit", type=int, default=100, help="Maximum number of symbols to list (default: 100)"
    )
    p_sum.add_argument("--offset", type=int, default=0, help="Pagination offset (default: 0)")
    p_sum.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_sum.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_summary"))

    # references
    p_refs = sub.add_parser(
        "references",
        help="Find incoming callers and references to a symbol",
        description=(
            "Search call sites, inheritance, and usages pointing to a function, method, or class."
        ),
    )
    p_refs.add_argument("symbol", help="Target symbol name to find references for")
    p_refs.add_argument("--file", default=None, help="Optional file path to disambiguate symbol")
    p_refs.add_argument(
        "--kind",
        default=None,
        choices=["calls", "references", "inherits", "implements", "routes"],
        help="Filter by relation type",
    )
    p_refs.add_argument("--path", default=".", help="Project root directory path")
    p_refs.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_refs.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_references"))

    # dependencies
    p_deps = sub.add_parser(
        "dependencies",
        help="Inspect file-level imports and inbound dependents (internal/stdlib/third-party)",
        description=(
            "Inspect internal project modules, third-party packages, "
            "and standard library dependencies."
        ),
    )
    p_deps.add_argument("file_path", help="Relative or absolute file path to analyze")
    p_deps.add_argument(
        "--reverse",
        "--dependents",
        dest="reverse",
        action="store_true",
        default=False,
        help="Show only inbound dependents (files that import this file)",
    )
    p_deps.add_argument("--path", default=".", help="Project root directory path")
    p_deps.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_deps.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_dependencies"))

    # deps (transitive dependency resolution & root-cause visualization)
    p_transitive_deps = sub.add_parser(
        "deps",
        help="Inspect lockfile package graphs, causation chains, and version conflicts",
        description=(
            "Inspect project package graphs across lockfiles (uv.lock, package-lock.json, "
            "Cargo.lock) to pinpoint why transitive packages are installed and resolve conflicts."
        ),
    )
    deps_sub = p_transitive_deps.add_subparsers(dest="deps_action", required=True)

    # deps why
    p_why = deps_sub.add_parser(
        "why",
        help="Explain why a transitive package is installed by finding all root causation paths",
    )
    p_why.add_argument("package", help="Target package name (e.g. 'certifi', 'idna', 'qs')")
    p_why.add_argument("--path", default=".", help="Project root directory path (default: .)")
    p_why.add_argument("--json", action="store_true", default=False, help="Emit JSON output")

    # deps tree
    p_tree = deps_sub.add_parser(
        "tree",
        help="Render top-down package dependency tree from root manifest dependencies",
    )
    p_tree.add_argument(
        "--target",
        default=None,
        help="Filter tree to causation paths reaching this target package",
    )
    p_tree.add_argument(
        "--depth",
        type=int,
        default=4,
        help="Maximum depth of nested package dependencies (default: 4)",
    )
    p_tree.add_argument("--path", default=".", help="Project root directory path (default: .)")
    p_tree.add_argument("--json", action="store_true", default=False, help="Emit JSON output")

    # deps conflicts
    p_conflicts = deps_sub.add_parser(
        "conflicts",
        help="Audit lockfiles for diamond dependency version collisions",
    )
    p_conflicts.add_argument("--path", default=".", help="Project root directory path (default: .)")
    p_conflicts.add_argument("--json", action="store_true", default=False, help="Emit JSON output")

    p_transitive_deps.set_defaults(func=_lazy_cmd("vibetrace.cli_deps", "cmd_deps"))

    # serve
    p_serve = sub.add_parser(
        "serve",
        help="Start the VibeTrace API & Map Room WebSocket server",
        description=(
            "Launch FastAPI backend with bidirectional WebSocket support "
            "for interactive visualizers and agent tracking."
        ),
    )
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    p_serve.add_argument(
        "--path", default=".", help="Project workspace path (default: current directory)"
    )
    p_serve.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_serve"))

    # hooks
    p_hooks = sub.add_parser(
        "hooks",
        help="Manage automated post-commit and post-merge indexer hooks",
        description=(
            "Inspect, install, and uninstall post-commit and post-merge "
            "background index synchronization."
        ),
    )
    p_hooks.add_argument(
        "action",
        nargs="?",
        choices=["status", "install", "uninstall"],
        default="status",
        help=(
            "Hook action: 'status' (inspect configuration), "
            "'install' (configure hooks), 'uninstall' (remove hooks)"
        ),
    )
    p_hooks.add_argument(
        "--provider",
        choices=["auto", "lefthook", "git"],
        default="auto",
        help=(
            "Hook provider to configure: 'auto' (detect existing), "
            "'lefthook', or 'git' (default: auto)"
        ),
    )
    p_hooks.add_argument("--path", default=".", help="Project root directory path")
    p_hooks.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_hooks.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_hooks"))

    # init
    p_init = sub.add_parser(
        "init",
        help="Initialize VibeTrace in workspace (.gitignore, skill, isolated db)",
        description=(
            "Set up a project workspace with local .gitignore rules, install the "
            "vibetrace-navigator agent skill, and perform initial indexing."
        ),
    )
    p_init.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Project workspace path to initialize (default: current directory)",
    )
    p_init.add_argument(
        "--no-index", action="store_true", help="Skip running initial index immediately"
    )
    p_init.add_argument(
        "--global",
        dest="global_skill",
        action="store_true",
        help="Also install skill into user global agent skills directory",
    )
    p_init.add_argument(
        "--hooks",
        action="store_true",
        default=False,
        help="Automatically install Git/Lefthook pre-commit guard hooks",
    )
    p_init.add_argument(
        "--project",
        action="store_true",
        default=False,
        help="Initialize as a federated multi-repository / monorepo workspace",
    )
    p_init.add_argument(
        "--skills-dir",
        dest="skills_dir",
        default=None,
        help="Custom directory path to install agent skills (defaults to .agents/skills/)",
    )
    init_mode_group = p_init.add_mutually_exclusive_group()
    init_mode_group.add_argument(
        "-y",
        "--yes",
        dest="yes",
        action="store_true",
        default=False,
        help="Run non-interactively using defaults (default behavior; explicit for scripts/CI)",
    )
    init_mode_group.add_argument(
        "--interactive",
        action="store_true",
        default=False,
        help="Run interactive configuration prompts (requires an interactive TTY)",
    )
    p_init.add_argument(
        "--embed",
        dest="codebase_embeddings",
        action="store_true",
        default=None,
        help="Enable codebase vector embeddings in generated config",
    )
    p_init.add_argument(
        "--no-embed",
        dest="codebase_embeddings",
        action="store_false",
        help="Explicitly disable codebase vector embeddings",
    )
    p_init.add_argument(
        "--device",
        choices=["gpu", "cpu"],
        default=None,
        help="Compute device for vector embeddings (gpu or cpu)",
    )
    p_init.add_argument(
        "--include-tests",
        action="store_true",
        default=None,
        help="Include test files in default Quality and Security analysis",
    )
    p_init.add_argument(
        "--sonar",
        dest="enable_sonar",
        action="store_true",
        default=None,
        help="Enable optional SonarQube / SonarLint Tier-2 rules",
    )
    p_init.add_argument(
        "--no-sonar",
        dest="enable_sonar",
        action="store_false",
        help="Disable optional SonarQube / SonarLint Tier-2 rules",
    )
    p_init.add_argument(
        "--install-lsp",
        dest="install_lsp",
        action="store_true",
        default=True,
        help="Offer to install missing LSP servers during --interactive setup (default)",
    )
    p_init.add_argument(
        "--no-lsp",
        dest="install_lsp",
        action="store_false",
        help="Skip LSP server installation prompts during --interactive setup",
    )
    p_init.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_init.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_init"))

    # skill
    p_skill = sub.add_parser(
        "skill",
        help="Manage and install VibeTrace agent skills",
        description="Install the vibetrace-navigator skill for AI agents in workspace or globally.",
    )
    p_skill.add_argument(
        "action",
        nargs="?",
        choices=["install"],
        default="install",
        help="Skill action: 'install' (default: install)",
    )
    p_skill.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_skill.add_argument(
        "--global",
        dest="global_skill",
        action="store_true",
        help="Install into user global agent skills directory",
    )
    p_skill.add_argument("--json", action="store_true", default=False, help="Emit JSON output")
    p_skill.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_skill"))

    # mcp
    p_mcp = sub.add_parser(
        "mcp",
        help="Launch VibeTrace Model Context Protocol (MCP) stdio server",
        description="Run the MCP stdio transport server for Claude, Cursor, and other agents.",
    )
    p_mcp.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_mcp.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_mcp"))

    # docs
    p_docs = sub.add_parser(
        "docs",
        help="Manage and search documentation catalogs (.md, .txt, .pdf)",
        description="Index and search multi-catalog documentation with hybrid RRF.",
    )
    docs_sub = p_docs.add_subparsers(dest="docs_action", required=True)

    # docs catalog
    p_cat = docs_sub.add_parser("catalog", help="Manage documentation catalogs")
    cat_sub = p_cat.add_subparsers(dest="catalog_action", required=True)

    p_cat_add = cat_sub.add_parser("add", help="Add path to a documentation catalog")
    p_cat_add.add_argument("name", help="Catalog name (e.g. 'default', 'specs', 'master_stack')")
    p_cat_add.add_argument(
        "path",
        help=(
            "Folder, file, or glob pattern to add. "
            "Folder/file entries support .md, .markdown, .txt, .pdf; "
            "glob patterns match Markdown files only (e.g. 'src/**/README.md'; case-insensitive)"
        ),
    )
    p_cat_add.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Add to global config (~/.vibetrace/config.toml)",
    )

    cat_sub.add_parser("list", help="List all documentation catalogs")

    p_cat_rm = cat_sub.add_parser("remove", help="Remove a documentation catalog")
    p_cat_rm.add_argument("name", help="Catalog name to remove")
    p_cat_rm.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Remove from global config",
    )

    # docs index
    p_doc_idx = docs_sub.add_parser("index", help="Index documentation catalogs")
    p_doc_idx.add_argument(
        "catalog",
        nargs="?",
        default=None,
        help="Specific catalog name to index (default: all)",
    )
    p_doc_idx.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Index global catalogs only",
    )
    p_doc_idx.add_argument(
        "--force",
        action="store_true",
        help="Force re-indexing without mtime check",
    )

    # docs search
    p_doc_search = docs_sub.add_parser(
        "search", help="Search documentation catalogs with hybrid RRF"
    )
    p_doc_search.add_argument("query", help="Search query string")
    p_doc_search.add_argument(
        "--catalog",
        default=None,
        help="Scope search to specific catalog",
    )
    p_doc_search.add_argument(
        "--scope",
        choices=["local", "global", "all"],
        default="local",
        help="Catalog search scope (default: local)",
    )
    p_doc_search.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Maximum number of chunks to return",
    )
    p_doc_search.add_argument(
        "--locale",
        default=None,
        help="Restrict or prioritize documentation to ISO locale (e.g. 'en', 'es', 'zh')",
    )

    # docs check
    p_doc_check = docs_sub.add_parser(
        "check",
        help="Audit documentation links against code symbols for dead links and stale names",
    )
    p_doc_check.add_argument(
        "--path",
        default=".",
        help="Project root directory path (default: current directory)",
    )
    p_doc_check.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Emit JSON output",
    )

    # docs sync-links
    p_doc_sync = docs_sub.add_parser(
        "sync-links",
        help="Scan indexed Markdown documentation chunks and sync symbol links with codebase",
    )
    p_doc_sync.add_argument(
        "--path",
        default=".",
        help="Project root directory path (default: current directory)",
    )
    p_doc_sync.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Emit JSON output",
    )

    p_docs.set_defaults(func=_lazy_cmd("vibetrace.cli_docs", "cmd_docs"))

    # guard
    p_guard = sub.add_parser(
        "guard",
        help="Pre-flight caller inspection to verify blast radius before editing code",
        description=(
            "Find all incoming callers, signatures, and call sites of a symbol "
            "to prevent breaking callers."
        ),
    )
    p_guard.add_argument(
        "symbol",
        nargs="?",
        default="",
        help="Target symbol name to inspect before editing",
    )
    p_guard.add_argument(
        "--staged",
        action="store_true",
        help="Inspect all symbol definitions modified in staged git diff",
    )
    p_guard.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any staged symbol modification affects callers",
    )
    p_guard.add_argument("--file", default=None, help="File path defining the target symbol")
    p_guard.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_guard.set_defaults(func=_lazy_cmd("vibetrace.cli_vibe", "cmd_guard"))

    # bundle
    p_bundle = sub.add_parser(
        "bundle",
        help="Assemble one-shot task context packed with docs, code slice, caller guard, and tests",
        description=(
            "One-shot token-bounded task context bundle for AI pair programming (<= 1,500 tokens)."
        ),
    )
    p_bundle.add_argument(
        "intent", nargs="?", default="", help="Natural language task intent or query"
    )
    p_bundle.add_argument("--symbol", default=None, help="Explicit target symbol override")
    p_bundle.add_argument(
        "--session",
        default=None,
        help="Session identifier for multi-turn adaptive sliding window tracking",
    )
    p_bundle.add_argument(
        "--focus",
        default=None,
        help="Shift active focus symbol down the call-stack in an active session",
    )
    p_bundle.add_argument(
        "--reset-session",
        action="store_true",
        help="Reset and clear an existing multi-turn adaptive session",
    )
    p_bundle.add_argument(
        "--budget",
        type=int,
        default=1500,
        help="Maximum token budget for context bundle (default: 1500)",
    )
    p_bundle.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_bundle.set_defaults(func=_lazy_cmd("vibetrace.cli_vibe", "cmd_bundle"))

    # report (architectural community report)
    p_report = sub.add_parser(
        "report",
        help="Generate a compact architectural briefing (communities, god nodes, bridges)",
        description=(
            "Cluster the indexed call graph into emergent communities and report "
            "god nodes, cross-community bridges, and edge confidence distribution."
        ),
    )
    p_report.add_argument(
        "--top",
        type=int,
        default=10,
        help="Number of top communities, god nodes, and bridges to include (default: 10)",
    )
    p_report.add_argument(
        "--write",
        default=None,
        help="Optional output file path to write the report (e.g. GRAPH_REPORT.md)",
    )
    p_report.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON instead of Markdown",
    )
    p_report.add_argument(
        "--no-sync",
        action="store_true",
        help="Skip automatic incremental indexing before generating the report",
    )
    p_report.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_report.set_defaults(func=_lazy_cmd("vibetrace.cli_vibe", "cmd_report"))

    # test (predictive test selection)
    p_test = sub.add_parser(
        "test",
        help="Execute only tests impacted by modified symbols",
        description=(
            "Select and execute tests impacted by git-changed symbols or specified targets."
        ),
    )
    p_test.add_argument(
        "--impacted",
        action="store_true",
        default=True,
        help="Find and run tests impacted by uncommitted or staged changes (default: True)",
    )
    p_test.add_argument(
        "--staged",
        action="store_true",
        help="Only analyze git staged changes instead of all working changes",
    )
    p_test.add_argument(
        "--symbol",
        default=None,
        help="Target symbol name to find impacted tests for",
    )
    p_test.add_argument(
        "--dry-run",
        action="store_true",
        help="List impacted tests and generated command without executing",
    )
    p_test.add_argument(
        "--runner",
        default=None,
        choices=["pytest", "bun", "go", "cargo"],
        help="Override test runner executable",
    )
    p_test.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_test.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_test"))

    # audit (architectural pattern & split triage)
    p_audit = sub.add_parser(
        "audit",
        help="Audit architectural patterns, security bounds, and execution splits",
        description="Audit code execution splits against .vibetrace/splits.toml baseline.",
    )
    p_audit_sub = p_audit.add_subparsers(dest="audit_target", required=True)

    p_splits = p_audit_sub.add_parser(
        "splits",
        help="Audit cross-module execution bifurcations against version-controlled baseline",
    )
    p_splits.add_argument("--symbol", default=None, help="Filter audit to a specific symbol")
    p_splits.add_argument(
        "--ci",
        action="store_true",
        help="Run in non-interactive CI mode (exit code 1 if unapproved or modified splits exist)",
    )
    p_splits.add_argument(
        "--strict",
        action="store_true",
        help="Fail CI if any split is flagged as RISK",
    )
    p_splits.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_splits.add_argument(
        "--approve",
        action="store_true",
        help="Approve matching split(s) into .vibetrace/splits.toml baseline",
    )
    p_splits.add_argument(
        "--status",
        default="approved",
        choices=["approved", "risk", "ignored"],
        help="Approval status when using --approve (default: approved)",
    )
    p_splits.add_argument(
        "--rationale",
        default="Architectural split verified via CLI",
        help="Rationale saved when approving splits with --approve",
    )
    p_splits.add_argument(
        "--max-lines",
        type=int,
        default=None,
        help="Override max lines per file threshold (default from .vibetrace.toml [splits])",
    )
    p_splits.add_argument(
        "--margin",
        type=int,
        default=None,
        help="Override buffer margin lines above max-lines (default from .vibetrace.toml [splits])",
    )
    p_splits.set_defaults(func=_lazy_cmd("vibetrace.cli_audit", "cmd_audit_splits"))

    p_security = p_audit_sub.add_parser(
        "security",
        help="Audit code for security vulnerabilities against .vibetrace/security.toml baseline",
    )
    p_security.add_argument("--file", default=None, help="Filter audit to a specific file")
    p_security.add_argument(
        "--ci",
        action="store_true",
        help="Run in CI mode (fails on unapproved or modified vulnerabilities)",
    )
    p_security.add_argument(
        "--strict",
        action="store_true",
        help="Fail CI on MEDIUM severity vulnerabilities as well as CRITICAL/HIGH",
    )
    p_security.add_argument(
        "--fail-on",
        default="HIGH",
        choices=["CRITICAL", "HIGH", "MEDIUM", "LOW"],
        help="Minimum severity threshold to trigger non-zero CI exit (default: HIGH)",
    )
    p_security.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_security.add_argument(
        "--update",
        action="store_true",
        help="Force refresh vulnerability intelligence from Google OSV (bypassing 24h cache)",
    )
    p_security.add_argument(
        "--skip-deps",
        action="store_true",
        help="Skip dependency lockfile CVE checking (AST code scan only)",
    )
    p_security.add_argument(
        "--no-taint",
        action="store_true",
        help="Disable call-graph taint reachability escalation",
    )
    p_security.add_argument(
        "--fix",
        action="store_true",
        help="Emit AI remediation prompts and compliant patch patterns for unapproved findings",
    )
    p_security.add_argument(
        "--sarif",
        action="store_true",
        help="Output audit report in OASIS SARIF 2.1.0 JSON format for GitHub Code Scanning / IDEs",
    )
    p_security.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output for machine parsing",
    )
    p_security.add_argument(
        "--summary",
        action="store_true",
        help="Emit executive summary matrix only (token-efficient for AI agents)",
    )
    p_security.add_argument(
        "--staged",
        action="store_true",
        help="Scan git staged changes only for hardcoded secrets (pre-commit blocker)",
    )
    p_security.add_argument(
        "--include-tests",
        action="store_true",
        help="Include test directories and test files in AST security scanning",
    )
    p_security.add_argument(
        "--approve",
        action="store_true",
        help="Approve current unapproved findings into .vibetrace/security.toml baseline",
    )
    p_security.add_argument(
        "--rationale",
        default="Security review verified via CLI",
        help="Rationale saved when approving security exceptions with --approve",
    )
    p_security.add_argument(
        "--tag",
        default="risk-accepted",
        choices=["no-alternative", "risk-accepted", "false-positive", "compensating-control"],
        help="Disposition tag saved when approving exceptions with --approve",
    )
    p_security.add_argument(
        "--image",
        default=None,
        help="Audit a built local or remote container image tag via Trivy (e.g. myapp:latest)",
    )
    p_security.add_argument(
        "--skip-trivy",
        action="store_true",
        help="Skip external Trivy container and OS package scanning even if Trivy is installed",
    )
    p_security.add_argument(
        "--skip-semgrep",
        action="store_true",
        help="Skip external Semgrep CLI SAST scanning even if Semgrep is installed",
    )
    p_security.add_argument(
        "--sonar",
        action="store_true",
        help="Enable optional Tier-2 SonarLint Headless Java Engine for security & ReDoS rules",
    )
    p_security.add_argument(
        "--all",
        dest="scan_all",
        action="store_true",
        help="Scan all project files instead of only changed/untracked Git files",
    )
    p_security.add_argument(
        "--status",
        action="store_true",
        help="Show the last saved security audit summary and category status",
    )
    p_security.set_defaults(func=_lazy_cmd("vibetrace.cli_audit", "cmd_audit_security"))

    p_quality = p_audit_sub.add_parser(
        "quality",
        help="Audit code for cognitive complexity and clean code smells",
    )
    p_quality.add_argument(
        "--file", default=None, help="Filter audit to a specific file or directory"
    )
    p_quality.add_argument(
        "--fix",
        action="store_true",
        help="Apply automated safe fixes via Ruff and Biome sub-engines",
    )
    p_quality.add_argument(
        "--update",
        action="store_true",
        help="Force refresh quality rule definitions from remote catalog",
    )
    p_quality.add_argument(
        "--ci",
        action="store_true",
        help="Run in CI mode (fails on unapproved or modified quality issues)",
    )
    p_quality.add_argument(
        "--strict",
        action="store_true",
        help="Fail CI on MEDIUM severity issues (e.g. S1066 mergeable ifs, S134 deep nesting)",
    )
    p_quality.add_argument(
        "--fail-on",
        default="HIGH",
        choices=["HIGH", "MEDIUM", "LOW"],
        help="Minimum severity threshold to trigger non-zero CI exit (default: HIGH)",
    )
    p_quality.add_argument(
        "--threshold",
        type=int,
        default=15,
        help="Maximum allowable cognitive complexity score per function (default: 15)",
    )
    p_quality.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_quality.add_argument(
        "--sarif",
        action="store_true",
        help="Output audit report in OASIS SARIF 2.1.0 JSON format for GitHub Code Scanning / IDEs",
    )
    p_quality.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output for machine parsing",
    )
    p_quality.add_argument(
        "--summary",
        action="store_true",
        help="Emit executive summary matrix only (token-efficient for AI agents)",
    )
    p_quality.add_argument(
        "--unapproved",
        action="store_true",
        help="Filter output strictly to unapproved findings needing triage or fixing",
    )
    p_quality.add_argument(
        "--include-tests",
        action="store_true",
        help="Include test directories and test files in quality audit",
    )
    p_quality.add_argument(
        "--typecheck",
        action="store_true",
        help="Run incremental TypeScript compiler (tsc) type-check pass across TS/TSX files",
    )
    p_quality.add_argument(
        "--sonar",
        action="store_true",
        help="Enable optional Tier-2 SonarLint Headless Java Engine (sonarlint-ls.jar)",
    )
    p_quality.add_argument(
        "--all",
        dest="scan_all",
        action="store_true",
        help="Scan all project files instead of only changed/untracked Git files",
    )
    p_quality.add_argument(
        "--approve",
        action="store_true",
        help="Approve current unapproved findings into .vibetrace/quality.toml baseline",
    )
    p_quality.add_argument(
        "--rationale",
        default="Code quality review verified via CLI",
        help="Rationale saved when approving quality exceptions with --approve",
    )
    p_quality.add_argument(
        "--tag",
        default="intentional",
        choices=["intentional", "legacy", "perf-critical"],
        help="Disposition tag saved when approving exceptions with --approve",
    )
    p_quality.add_argument(
        "--status",
        action="store_true",
        help="Show the last saved quality audit summary and category status",
    )
    p_quality.add_argument(
        "--trust-local-tools",
        dest="trust_local_tools",
        action="store_true",
        default=False,
        help=(
            "Trust and allow executing repository-local linter binaries "
            "(e.g. .venv/bin, node_modules/.bin, vendor/bin)"
        ),
    )
    p_quality.set_defaults(func=_lazy_cmd("vibetrace.cli_audit", "cmd_audit_quality"))

    # audit fix-deps
    p_fix_deps = p_audit_sub.add_parser(
        "fix-deps",
        help="Automatically patch vulnerable dependencies or mitigate unpatched CVEs",
        description=(
            "Resolve minimal safe versions for package CVEs and run native package "
            "managers. For unpatched CVEs, performs AST reachability analysis and "
            "proposes call-site guards or baseline suppressions."
        ),
    )
    p_fix_deps.add_argument(
        "--apply",
        action="store_true",
        default=False,
        help="Apply package upgrades via native package manager (uv, bun, cargo, go)",
    )
    p_fix_deps.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Preview patch plan and reachability audit without modifying files (default: True)",
    )
    p_fix_deps.add_argument(
        "--package",
        default=None,
        help="Filter remediation to a single specific package name",
    )
    p_fix_deps.add_argument(
        "--suppress-unpatched",
        action="store_true",
        default=False,
        help="Automatically record baseline exceptions for verified uncalled unpatched CVEs",
    )
    p_fix_deps.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_fix_deps.set_defaults(func=_lazy_cmd("vibetrace.cli_audit", "cmd_audit_fix_deps"))

    # audit pr-taint
    p_pr_taint = p_audit_sub.add_parser(
        "pr-taint",
        help="Run PR-scoped taint analysis with inline remediation suggestions",
        description=(
            "Audits Git PR diffs for inter-procedural taint reachability, synthesizes "
            "ready-to-merge safe code replacements, and formats inline GitHub suggestions."
        ),
    )
    p_pr_taint.add_argument(
        "--base",
        default="main",
        help="Base branch/commit to diff against (default: main)",
    )
    p_pr_taint.add_argument(
        "--staged",
        action="store_true",
        default=False,
        help="Analyze staged changes only instead of branch diff",
    )
    p_pr_taint.add_argument(
        "--pr",
        type=int,
        default=None,
        help="GitHub Pull Request number for online review comments",
    )
    p_pr_taint.add_argument(
        "--post",
        action="store_true",
        default=False,
        help="Submit inline review comments to GitHub PR using GITHUB_TOKEN",
    )
    p_pr_taint.add_argument(
        "--apply",
        action="store_true",
        default=False,
        help="Automatically apply synthesized safe code replacements to local files",
    )
    p_pr_taint.add_argument(
        "--output-md",
        default=None,
        help="Write GitHub-flavored markdown review summary to specified file path",
    )
    p_pr_taint.add_argument(
        "--path", default=".", help="Project root directory path (default: current directory)"
    )
    p_pr_taint.set_defaults(func=_lazy_cmd("vibetrace.cli_audit", "cmd_audit_pr_taint"))

    # review (unified AI code review gate)
    p_review = sub.add_parser(
        "review",
        help="Run unified 1-call AI code review (Security + Split Audit + Caller Guard)",
    )
    p_review.add_argument(
        "path", nargs="?", default=".", help="Project root path (default: current directory)"
    )
    p_review.add_argument(
        "--full",
        action="store_true",
        help="Review the entire repository instead of only git-changed files",
    )
    p_review.add_argument(
        "--deps",
        "--check-deps",
        dest="deps",
        action="store_true",
        help="Include OSV dependency lockfile CVE checks in the review",
    )
    p_review.add_argument(
        "--ci",
        action="store_true",
        help="Exit with code 1 if any unapproved or modified security/split issues exist",
    )
    p_review.add_argument(
        "--min-coverage",
        type=float,
        default=None,
        help="Minimum test coverage percentage for modified symbols (default: 80.0)",
    )
    p_review.add_argument(
        "--strict",
        action="store_true",
        help="Enforce test coverage threshold as a hard fail in the Quality Gate",
    )
    p_review.add_argument(
        "--sarif",
        dest="sarif",
        default=None,
        help="Optional path to external SARIF file (Semgrep, Sonar, CodeQL) to ingest and enrich",
    )
    p_review.add_argument(
        "--typecheck",
        action="store_true",
        help="Run incremental TypeScript compiler (tsc) type-check pass during review",
    )
    p_review.add_argument(
        "--sonar",
        action="store_true",
        help="Enable optional Tier-2 SonarLint Headless Java Engine during review",
    )
    p_review.add_argument(
        "--trust-local-tools",
        dest="trust_local_tools",
        action="store_true",
        default=False,
        help="Trust and allow executing repository-local linter binaries during review",
    )
    p_review.set_defaults(func=_lazy_cmd("vibetrace.cli_audit", "cmd_review"))

    # diagnose
    p_diagnose = sub.add_parser(
        "diagnose",
        help="360° symbol diagnosis (slice, callers, blast radius, specs, tests)",
        description=(
            "Consolidated agentic diagnosis: inspects source slice, callee contracts, "
            "incoming callers with line numbers, transitive blast radius, linked documentation, "
            "and sibling test fixtures in 1 round-trip."
        ),
    )
    p_diagnose.add_argument("symbol", help="Target symbol name to diagnose")
    p_diagnose.add_argument(
        "--depth", type=int, default=2, help="Blast radius traversal depth (default: 2)"
    )
    p_diagnose.add_argument(
        "--no-code", action="store_true", help="Exclude source code slice from output"
    )
    p_diagnose.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_diagnose"))

    # dead-code
    p_dead = sub.add_parser(
        "dead-code",
        help="List functions, methods, and classes with zero incoming graph references",
    )
    p_dead.add_argument("path", nargs="?", default=".", help="Project path (default: .)")
    p_dead.add_argument(
        "--limit", type=int, default=100, help="Max symbols to return (default: 100)"
    )
    p_dead.add_argument(
        "--include-tests", action="store_true", help="Include symbols in test files"
    )
    p_dead.add_argument(
        "--exclude-exported",
        action="store_true",
        default=None,
        help="Exclude exported/public API symbols from dead-code reports",
    )
    p_dead.add_argument(
        "--no-lsp",
        dest="no_lsp",
        action="store_true",
        help="Disable LSP verification (use AST graph only)",
    )
    p_dead.set_defaults(func=_lazy_cmd("vibetrace.cli_commands", "cmd_dead_code"))

    # tools (sub-engine health status and on-demand provisioning)
    p_tools = sub.add_parser(
        "tools",
        help="Manage polyglot quality sub-engines (status, doctor, install)",
        description=(
            "Check availability of ecosystem linters (Ruff, Biome, Clippy, PHPStan) "
            "and provision standalone runners on demand."
        ),
    )
    p_tools.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "doctor", "list", "install", "install-lsp"],
        help="Action to perform (status, doctor, list, install, install-lsp; default: status)",
    )
    p_tools.add_argument(
        "language",
        nargs="?",
        default="",
        help=(
            "Target language/tool for install "
            "(e.g. php, python, typescript, go, rust, semgrep, trivy, sonar, or all)"
        ),
    )
    p_tools.add_argument(
        "--path",
        default=".",
        help="Target project path for local tool provisioning (default: .)",
    )
    p_tools.set_defaults(func=_lazy_cmd("vibetrace.cli_tools", "cmd_tools"))

    # config (sub-engine presets and settings)
    register_config_parser(sub)

    # project (federated multi-repo workspace)
    register_project_parser(sub)

    # Accept global flags after the subcommand too; SUPPRESS keeps root-level values intact.
    def _add_common_flags(parser_obj: argparse.ArgumentParser) -> None:
        if not any("--root" in a.option_strings for a in parser_obj._actions):
            parser_obj.add_argument(
                "--root", default=argparse.SUPPRESS, help="Project root path override"
            )
        if not any("--no-sync" in a.option_strings for a in parser_obj._actions):
            parser_obj.add_argument("--no-sync", action="store_true", default=argparse.SUPPRESS)
        if not any("--json" in a.option_strings for a in parser_obj._actions):
            parser_obj.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if not any("--verbose" in a.option_strings for a in parser_obj._actions):
            parser_obj.add_argument(
                "-v",
                "--verbose",
                action="store_true",
                default=argparse.SUPPRESS,
                help="Enable verbose step-by-step diagnostic logging and tracebacks",
            )

        for act in parser_obj._actions:
            if isinstance(act, argparse._SubParsersAction):
                for child_p in act.choices.values():
                    _add_common_flags(child_p)

    for sp in sub.choices.values():
        _add_common_flags(sp)

    return parser


def main(argv: list[str] | None = None) -> int:
    if sys.platform == "win32":
        try:
            reconfig_out = getattr(sys.stdout, "reconfigure", None)
            if callable(reconfig_out):
                reconfig_out(encoding="utf-8")
            reconfig_err = getattr(sys.stderr, "reconfigure", None)
            if callable(reconfig_err):
                reconfig_err(encoding="utf-8")
        except Exception:
            pass

    eff_argv = sys.argv[1:] if argv is None else argv
    top_json = "--json" in eff_argv
    top_verbose = "-v" in eff_argv or "--verbose" in eff_argv
    parser = build_parser()
    args = parser.parse_args(argv)
    if top_json:
        args.json = True
    args.verbose = bool(getattr(args, "verbose", False) or top_verbose)
    if getattr(args, "root", None) and getattr(args, "path", ".") == ".":
        args.path = args.root

    from vibetrace.observability import configure_logging, format_error_dict, format_error_text

    proj_hint = getattr(args, "root", None) or getattr(args, "path", None)
    configure_logging(verbose=args.verbose, project_root=proj_hint)

    try:
        code = int(args.func(args))
    except Exception as exc:
        cmd_ctx = f"command '{getattr(args, 'command', 'vibetrace')}'"
        if getattr(args, "json", False):
            import json

            print(
                json.dumps(
                    format_error_dict(exc, context=cmd_ctx, verbose=args.verbose),
                    indent=2,
                )
            )
        else:
            print(
                format_error_text(exc, context=cmd_ctx, verbose=args.verbose),
                file=sys.stderr,
            )
        code = 1

    if argv is None:
        sys.exit(code)
    return code


if __name__ == "__main__":
    main()
