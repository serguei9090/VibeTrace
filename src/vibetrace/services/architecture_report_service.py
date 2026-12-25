"""Pure-Python Louvain community clustering and compact architectural briefing."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from vibetrace.indexer.db import IndexerDB

_EXCLUDED_NODE_KINDS = frozenset({"module"})
_MAX_LOUVAIN_PASSES = 10
_MAX_LOCAL_MOVES = 20


class CommunitySummary(BaseModel):
    id: int
    label: str
    node_count: int
    top_symbols: list[str]
    internal_edge_ratio: float


class GodNodeSummary(BaseModel):
    node_id: str
    name: str
    kind: str
    file_path: str
    start_line: int | None = None
    fan_in: int
    fan_out: int
    total_degree: int
    community_id: int


class BridgeEdgeSummary(BaseModel):
    from_symbol: str
    to_symbol: str
    from_community: int
    to_community: int
    relation_type: str
    confidence: str
    is_doc_link: bool = False


class ArchitectureReport(BaseModel):
    total_nodes: int
    total_edges: int
    community_count: int
    communities: list[CommunitySummary]
    god_nodes: list[GodNodeSummary]
    bridges: list[BridgeEdgeSummary]
    confidence_counts: dict[str, int]


def _normalize_confidence(value: Any) -> str:
    raw = str(value or "exact").strip().lower()
    if raw in {"exact", "inferred", "ambiguous"}:
        return raw
    return "inferred"


def _label_for_community(nodes: list[dict[str, Any]]) -> str:
    prefix_counts: Counter[str] = Counter()
    for n in nodes:
        fp = str(n.get("file_path") or "").replace("\\", "/").strip("/")
        if not fp:
            continue
        parts = fp.split("/")
        if len(parts) >= 2:
            prefix = "/".join(parts[:-1])
        else:
            prefix = parts[0]
        prefix_counts[prefix] += 1
    if not prefix_counts:
        return "core"
    return prefix_counts.most_common(1)[0][0]


def _louvain_communities(
    node_ids: list[str],
    adj: dict[str, dict[str, float]],
) -> dict[str, int]:
    """Deterministic pure-Python Louvain modularity clustering on undirected weighted edges."""
    if not node_ids:
        return {}

    sorted_nodes = sorted(node_ids)
    total_weight = 0.0
    degree: dict[str, float] = {}
    for nid in sorted_nodes:
        w = sum(adj.get(nid, {}).values())
        degree[nid] = w
        total_weight += w

    m2 = total_weight  # sum of degrees == 2m
    if m2 <= 0.0:
        return {nid: idx for idx, nid in enumerate(sorted_nodes)}

    # Start with each node in its own community
    node_to_comm: dict[str, int] = {nid: idx for idx, nid in enumerate(sorted_nodes)}
    comm_tot: dict[int, float] = {idx: degree[nid] for idx, nid in enumerate(sorted_nodes)}

    # Marker: O(passes * |E|) pure-Python Louvain -> move to Rust crate if repos exceed ~50k nodes
    for _pass in range(_MAX_LOUVAIN_PASSES):
        moved_any = False
        for _iter in range(_MAX_LOCAL_MOVES):
            local_moved = False
            for nid in sorted_nodes:
                neighbors = adj.get(nid)
                if not neighbors:
                    continue
                cur_comm = node_to_comm[nid]
                ki = degree[nid]

                # Sum edge weights to each neighboring community
                weights_by_comm: dict[int, float] = defaultdict(float)
                for nbr, w in neighbors.items():
                    if nbr == nid:
                        continue
                    weights_by_comm[node_to_comm[nbr]] += w

                if not weights_by_comm:
                    continue

                # Temporarily remove node from current community
                comm_tot[cur_comm] -= ki
                best_comm = cur_comm
                best_gain = 0.0
                # Baseline gain for staying in cur_comm
                cur_w = weights_by_comm.get(cur_comm, 0.0)
                base_score = cur_w - (comm_tot[cur_comm] * ki) / m2

                for cand_comm in sorted(weights_by_comm.keys()):
                    if cand_comm == cur_comm:
                        continue
                    cand_score = weights_by_comm[cand_comm] - (comm_tot[cand_comm] * ki) / m2
                    gain = cand_score - base_score
                    if gain > best_gain + 1e-9:
                        best_gain = gain
                        best_comm = cand_comm

                node_to_comm[nid] = best_comm
                comm_tot[best_comm] += ki
                if best_comm != cur_comm:
                    local_moved = True
                    moved_any = True

            if not local_moved:
                break
        if not moved_any:
            break

    # Compact community IDs ordered deterministically by size desc, then lowest member id
    groups: dict[int, list[str]] = defaultdict(list)
    for nid, cid in node_to_comm.items():
        groups[cid].append(nid)
    ordered_groups = sorted(groups.values(), key=lambda g: (-len(g), min(g)))
    final_map: dict[str, int] = {}
    for new_id, members in enumerate(ordered_groups):
        for nid in members:
            final_map[nid] = new_id
    return final_map


def _fetch_doc_rows(conn: Any, limit: int) -> list[tuple[str, str]]:
    """Read optional doc_symbol_links rows if present."""
    try:
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_symbol_links'"
        ).fetchone()
        if not table_exists:
            return []
        rows = conn.execute(
            "SELECT doc_path, symbol_id FROM doc_symbol_links LIMIT ?",
            (max(1, limit),),
        ).fetchall()
        return [
            (
                str(row["doc_path"] if isinstance(row, dict) else row[0]),
                str(row["symbol_id"] if isinstance(row, dict) else row[1]),
            )
            for row in rows
        ]
    except Exception:
        return []


def _build_doc_bridges(
    doc_rows: list[tuple[str, str]],
    nodes_by_id: dict[str, dict[str, Any]],
    node_to_comm: dict[str, int],
    limit: int,
) -> list[BridgeEdgeSummary]:
    doc_bridges: list[BridgeEdgeSummary] = []
    for doc_path, sym_id in doc_rows:
        node = nodes_by_id.get(sym_id)
        if not node:
            continue
        cid = node_to_comm.get(sym_id, 0)
        doc_bridges.append(
            BridgeEdgeSummary(
                from_symbol=Path(doc_path).name,
                to_symbol=str(node["name"]),
                from_community=-1,
                to_community=cid,
                relation_type="documents",
                confidence="inferred",
                is_doc_link=True,
            )
        )
        if len(doc_bridges) >= limit:
            break
    return doc_bridges


def generate_architecture_report(
    db: IndexerDB,
    root: Path | None = None,
    top_n: int = 10,
) -> ArchitectureReport:
    """Compute communities, god nodes, and cross-community bridges from IndexerDB."""
    top_n = max(1, min(int(top_n), 50))
    with db._get_conn() as conn:
        node_rows = conn.execute(
            "SELECT id, name, kind, file_path, start_line FROM nodes"
        ).fetchall()
        edge_rows = conn.execute(
            "SELECT from_node_id, to_node_id, relation_type, confidence FROM edges"
        ).fetchall()
        doc_rows_raw = _fetch_doc_rows(conn, max(1, (top_n // 2) * 2))

    nodes_by_id: dict[str, dict[str, Any]] = {}
    for row in node_rows:
        nid = str(row[0])
        name = str(row[1] or "")
        kind = str(row[2] or "function")
        file_path = str(row[3] or "")
        start_line = int(row[4]) if row[4] is not None else None
        if not name or name.startswith("<") or kind in _EXCLUDED_NODE_KINDS:
            continue
        nodes_by_id[nid] = {
            "id": nid,
            "name": name,
            "kind": kind,
            "file_path": file_path,
            "start_line": start_line,
        }

    adj: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    fan_in: Counter[str] = Counter()
    fan_out: Counter[str] = Counter()
    confidence_counts: dict[str, int] = {"exact": 0, "inferred": 0, "ambiguous": 0}
    internal_edges: list[tuple[str, str, str, str]] = []

    for row in edge_rows:
        src = str(row[0])
        dst = str(row[1])
        rel = str(row[2] or "calls")
        conf = _normalize_confidence(row[3])
        confidence_counts[conf] = confidence_counts.get(conf, 0) + 1
        if src not in nodes_by_id or dst not in nodes_by_id or src == dst:
            continue
        internal_edges.append((src, dst, rel, conf))
        fan_out[src] += 1
        fan_in[dst] += 1
        adj[src][dst] += 1.0
        adj[dst][src] += 1.0

    node_to_comm = _louvain_communities(list(nodes_by_id.keys()), adj)

    comm_nodes: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for nid, node in nodes_by_id.items():
        cid = node_to_comm.get(nid, 0)
        comm_nodes[cid].append(node)

    comm_internal: Counter[int] = Counter()
    comm_total: Counter[int] = Counter()
    cross_edges: list[tuple[str, str, str, str, int, int]] = []

    for src, dst, rel, conf in internal_edges:
        cs = node_to_comm[src]
        cd = node_to_comm[dst]
        comm_total[cs] += 1
        comm_total[cd] += 1
        if cs == cd:
            comm_internal[cs] += 2
        else:
            cross_edges.append((src, dst, rel, conf, cs, cd))

    communities: list[CommunitySummary] = []
    for cid in sorted(comm_nodes.keys()):
        members = comm_nodes[cid]
        ranked_members = sorted(
            members,
            key=lambda n: (-(fan_in[n["id"]] + fan_out[n["id"]]), n["name"]),
        )
        total_c = comm_total.get(cid, 0)
        ratio = round(comm_internal.get(cid, 0) / total_c, 2) if total_c > 0 else 0.0
        communities.append(
            CommunitySummary(
                id=cid,
                label=_label_for_community(members),
                node_count=len(members),
                top_symbols=[m["name"] for m in ranked_members[:3]],
                internal_edge_ratio=ratio,
            )
        )

    god_ranked = sorted(
        nodes_by_id.values(),
        key=lambda n: (-(fan_in[n["id"]] + fan_out[n["id"]]), n["name"], n["id"]),
    )
    god_nodes = [
        GodNodeSummary(
            node_id=n["id"],
            name=n["name"],
            kind=n["kind"],
            file_path=n["file_path"],
            start_line=n["start_line"],
            fan_in=fan_in[n["id"]],
            fan_out=fan_out[n["id"]],
            total_degree=fan_in[n["id"]] + fan_out[n["id"]],
            community_id=node_to_comm.get(n["id"], 0),
        )
        for n in god_ranked[:top_n]
        if fan_in[n["id"]] + fan_out[n["id"]] > 0
    ]

    # Rank bridges by combined endpoint degree
    cross_edges.sort(
        key=lambda e: (
            -(fan_in[e[0]] + fan_out[e[0]] + fan_in[e[1]] + fan_out[e[1]]),
            nodes_by_id[e[0]]["name"],
            nodes_by_id[e[1]]["name"],
        )
    )
    bridges: list[BridgeEdgeSummary] = []
    seen_pairs: set[tuple[str, str]] = set()
    for src, dst, rel, conf, cs, cd in cross_edges:
        pair = (nodes_by_id[src]["name"], nodes_by_id[dst]["name"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        bridges.append(
            BridgeEdgeSummary(
                from_symbol=pair[0],
                to_symbol=pair[1],
                from_community=cs,
                to_community=cd,
                relation_type=rel,
                confidence=conf,
            )
        )
        if len(bridges) >= top_n:
            break

    doc_limit = max(1, top_n // 2)
    doc_bridges = _build_doc_bridges(doc_rows_raw, nodes_by_id, node_to_comm, limit=doc_limit)
    bridges.extend(doc_bridges)

    return ArchitectureReport(
        total_nodes=len(nodes_by_id),
        total_edges=len(internal_edges),
        community_count=len(communities),
        communities=communities[:top_n],
        god_nodes=god_nodes,
        bridges=bridges[: top_n + doc_limit],
        confidence_counts=confidence_counts,
    )


def format_architecture_report_md(report: ArchitectureReport, max_bytes: int = 1500) -> str:
    """Format a compact (<1.5 KB) Markdown architectural briefing for AI agents."""
    lines = [
        "# VibeTrace Architecture Report",
        f"- **Graph:** {report.total_nodes} symbols, {report.total_edges} internal edges, "
        f"{report.community_count} communities",
        f"- **Edge confidence:** exact={report.confidence_counts.get('exact', 0)}, "
        f"inferred={report.confidence_counts.get('inferred', 0)}, "
        f"ambiguous={report.confidence_counts.get('ambiguous', 0)}",
    ]

    if report.communities:
        lines.append("\n## Communities")
        for c in report.communities[:8]:
            syms = ", ".join(c.top_symbols[:3])
            lines.append(
                f"- `C{c.id}` **{c.label}** ({c.node_count} syms, "
                f"cohesion {c.internal_edge_ratio:.2f}): {syms}"
            )

    if report.god_nodes:
        lines.append("\n## God Nodes")
        for g in report.god_nodes[:6]:
            loc = f":{g.start_line}" if g.start_line else ""
            lines.append(
                f"- `{g.name}` (`C{g.community_id}`, in={g.fan_in}/out={g.fan_out}) "
                f"— `{g.file_path}{loc}`"
            )

    if report.bridges:
        lines.append("\n## Cross-Community Bridges")
        for b in report.bridges[:6]:
            src_c = "DOC" if b.is_doc_link else f"C{b.from_community}"
            lines.append(
                f"- `{b.from_symbol}` ({src_c}) -[{b.relation_type}:{b.confidence}]-> "
                f"`{b.to_symbol}` (C{b.to_community})"
            )

    text = "\n".join(lines)
    if len(text.encode("utf-8")) > max_bytes:
        # Trim cleanly at line boundaries to keep the briefing under max_bytes
        trimmed: list[str] = []
        size = 0
        for line in lines:
            line_bytes = len((line + "\n").encode("utf-8"))
            if size + line_bytes > max_bytes - 20:
                trimmed.append("... (truncated)")
                break
            trimmed.append(line)
            size += line_bytes
        text = "\n".join(trimmed)
    return text
