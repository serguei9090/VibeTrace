"""Top-down recursive call-tree hierarchy service for VibeTrace."""

from __future__ import annotations

import sys
from typing import Any

from pydantic import BaseModel, Field

from vibetrace.indexer.db import IndexerDB


class CallTreeNode(BaseModel):
    """A single node in a recursive execution call tree."""

    id: str
    name: str
    qualified_name: str
    kind: str
    file_path: str
    start_line: int | None = None
    end_line: int | None = None
    signature: str | None = None
    relation_type: str | None = None
    call_line: int | None = None
    depth: int = 0
    is_cycle: bool = False
    children: list[CallTreeNode] = Field(default_factory=list)


class CallTreeResult(BaseModel):
    """Result of top-down execution call-tree hierarchy construction."""

    root_symbol: str
    found: bool
    max_depth: int
    tree: CallTreeNode | None = None
    total_nodes: int = 0
    node_ids: list[str] = Field(default_factory=list)


def _resolve_root_node(
    db: IndexerDB, root_symbol: str, file_path: str | None = None
) -> dict[str, Any] | None:
    """Find the best-matching root node for the given symbol name."""
    clean = root_symbol.strip().removesuffix("()")
    exact = db.find_nodes_by_name(clean, file_path=file_path)
    if exact:
        return exact[0]
    prefix_candidates = db.search_ast_exact_or_prefix(clean, limit=10)
    if file_path:
        norm_file = file_path.replace("\\", "/").removeprefix("./")
        for p in prefix_candidates:
            if p.get("file_path") == norm_file:
                return p
    elif prefix_candidates:
        return prefix_candidates[0]
    return None


def build_call_tree(
    db: IndexerDB,
    root_symbol: str,
    max_depth: int = 3,
    relations: tuple[str, ...] = ("calls", "routes"),
    file_path: str | None = None,
    max_nodes: int = 500,
) -> CallTreeResult:
    """Build a top-down execution call-tree with cycle detection and node ceiling."""
    with db.connection_scope():
        root_data = _resolve_root_node(db, root_symbol, file_path=file_path)
        if not root_data:
            return CallTreeResult(root_symbol=root_symbol, found=False, max_depth=max_depth)

        # Prefetch callees per depth level in batched SQL queries filtered by relations
        neighbors_by_id: dict[str, list[dict[str, Any]]] = {}
        if relations and max_depth > 0 and max_nodes > 1:
            frontier = [root_data["id"]]
            for depth in range(max_depth):
                to_fetch = [nid for nid in dict.fromkeys(frontier) if nid not in neighbors_by_id]
                if not to_fetch:
                    break

                batch = db.get_neighbors_batch(to_fetch, "down", relation_types=relations)
                if not isinstance(batch, dict):
                    batch = {
                        nid: [
                            edge
                            for edge in db.get_neighbors(nid, "down")
                            if edge.get("relation_type") in relations
                        ]
                        for nid in to_fetch
                    }
                next_frontier: list[str] = []
                for nid in to_fetch:
                    raw_callees = batch.get(nid, [])
                    raw_callees.sort(
                        key=lambda x: (
                            x.get("call_line") if x.get("call_line") is not None else 999999,
                            x.get("name") or "",
                        )
                    )
                    # Deduplicate same child called at the same line
                    deduped: list[dict[str, Any]] = []
                    seen_child_at_line: set[tuple[str, int | None]] = set()
                    for edge in raw_callees:
                        pair_key = (edge["neighbor_id"], edge.get("call_line"))
                        if pair_key in seen_child_at_line:
                            continue
                        seen_child_at_line.add(pair_key)
                        deduped.append(edge)
                    neighbors_by_id[nid] = deduped

                    if depth + 1 < max_depth:
                        for edge in deduped:
                            child_id = edge["neighbor_id"]
                            if child_id not in neighbors_by_id:
                                next_frontier.append(child_id)

                frontier = next_frontier

    collected_node_ids: list[str] = [root_data["id"]]
    seen_node_ids: set[str] = {root_data["id"]}
    total_nodes_count = [1]

    def _traverse(
        node_id: str,
        node_info: dict[str, Any],
        current_depth: int,
        ancestor_ids: set[str],
        relation: str | None = None,
        call_line: int | None = None,
    ) -> CallTreeNode:
        is_cycle = node_id in ancestor_ids
        tree_node = CallTreeNode(
            id=node_id,
            name=node_info["name"],
            qualified_name=node_info.get("qualified_name") or node_info["name"],
            kind=node_info.get("kind") or "function",
            file_path=node_info.get("file_path") or "",
            start_line=node_info.get("start_line"),
            end_line=node_info.get("end_line"),
            signature=node_info.get("signature"),
            relation_type=relation,
            call_line=call_line,
            depth=current_depth,
            is_cycle=is_cycle,
        )

        if is_cycle or current_depth >= max_depth or total_nodes_count[0] >= max_nodes:
            return tree_node

        next_ancestors = ancestor_ids | {node_id}
        filtered_callees = neighbors_by_id.get(node_id, ())

        for edge in filtered_callees:
            if total_nodes_count[0] >= max_nodes:
                break
            child_id = edge["neighbor_id"]
            c_line = edge.get("call_line")
            rel = edge.get("relation_type", "calls")

            if child_id not in seen_node_ids:
                seen_node_ids.add(child_id)
                collected_node_ids.append(child_id)
            total_nodes_count[0] += 1

            child_tree = _traverse(
                node_id=child_id,
                node_info=edge,
                current_depth=current_depth + 1,
                ancestor_ids=next_ancestors,
                relation=rel,
                call_line=c_line,
            )
            tree_node.children.append(child_tree)

        return tree_node

    root_tree = _traverse(
        node_id=root_data["id"],
        node_info=root_data,
        current_depth=0,
        ancestor_ids=set(),
    )

    return CallTreeResult(
        root_symbol=root_symbol,
        found=True,
        max_depth=max_depth,
        tree=root_tree,
        total_nodes=total_nodes_count[0],
        node_ids=collected_node_ids,
    )


def _can_encode_unicode() -> bool:
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        "├── └── │".encode(encoding)
        return True
    except Exception:
        return False


def format_call_tree_md(result: CallTreeResult, ascii_only: bool | None = None) -> str:
    """Format CallTreeResult into a clean markdown call tree with ASCII/Unicode connectors."""
    if not result.found or not result.tree:
        return (
            f"## Call Tree: `{result.root_symbol}`\n"
            f"Symbol '{result.root_symbol}' not found in index."
        )

    use_ascii = (not _can_encode_unicode()) if ascii_only is None else ascii_only
    conn_last = "\\-- " if use_ascii else "└── "
    conn_mid = "|-- " if use_ascii else "├── "
    child_pipe = "|   " if use_ascii else "│   "
    child_space = "    "

    root = result.tree
    sig = f" `{root.signature}`" if root.signature else ""
    lines = [
        f"## Top-Down Call Tree: `{root.qualified_name}` (max depth: {result.max_depth})",
        f"**Root**: `{root.qualified_name}` ({root.kind}){sig}",
        f"**Location**: `{root.file_path}:L{root.start_line or 1}`",
        f"**Total Symbols in Hierarchy**: {result.total_nodes}",
        "",
        "```text",
    ]

    def _render_ascii(node: CallTreeNode, prefix: str = "", is_last: bool = True) -> None:
        if node.file_path in ("external", ""):
            loc = f"({node.file_path})" if node.file_path else ""
        else:
            loc = f"({node.file_path}:L{node.start_line or 1})"
        loc_str = f" {loc}" if loc else ""

        if node.depth == 0:
            lines.append(f"{node.name}{loc_str}")
        else:
            connector = conn_last if is_last else conn_mid
            call_at = f":L{node.call_line}" if node.call_line else ""
            rel = f"[{node.relation_type}{call_at}] " if node.relation_type else ""
            cycle_note = " (recursive / cycle)" if node.is_cycle else ""
            lines.append(f"{prefix}{connector}{rel}{node.name}{loc_str}{cycle_note}")

        child_prefix = prefix + (child_space if is_last else child_pipe) if node.depth > 0 else ""
        for idx, child in enumerate(node.children):
            is_child_last = idx == len(node.children) - 1
            _render_ascii(child, child_prefix, is_child_last)

    _render_ascii(root)
    lines.append("```")
    return "\n".join(lines)
