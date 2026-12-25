"""Tests for Agent Atlas: architecture report, Louvain clustering, and token telemetry."""

from __future__ import annotations

from pathlib import Path

from vibetrace.indexer.db import IndexerDB
from vibetrace.indexer.models import Edge, Node
from vibetrace.services.architecture_report_service import (
    format_architecture_report_md,
    generate_architecture_report,
)
from vibetrace.services.token_telemetry import (
    compute_token_savings,
    estimate_tokens,
    format_token_savings_line,
)


def _seed_graph(db: IndexerDB) -> None:
    # Two clear clusters connected by a single bridge edge
    nodes = [
        Node(
            id="a1", name="auth_entry", kind="function", file_path="src/auth/entry.py", start_line=1
        ),
        Node(
            id="a2",
            name="verify_token",
            kind="function",
            file_path="src/auth/jwt.py",
            start_line=10,
        ),
        Node(
            id="a3", name="hash_pw", kind="function", file_path="src/auth/crypto.py", start_line=5
        ),
        Node(
            id="b1",
            name="bill_order",
            kind="function",
            file_path="src/billing/order.py",
            start_line=1,
        ),
        Node(
            id="b2",
            name="charge_card",
            kind="function",
            file_path="src/billing/stripe.py",
            start_line=8,
        ),
        Node(
            id="b3",
            name="save_invoice",
            kind="function",
            file_path="src/billing/db.py",
            start_line=4,
        ),
    ]
    edges = [
        Edge(from_node_id="a1", to_node_id="a2", relation_type="calls", confidence="exact"),
        Edge(from_node_id="a2", to_node_id="a3", relation_type="calls", confidence="exact"),
        Edge(from_node_id="a1", to_node_id="a3", relation_type="calls", confidence="inferred"),
        Edge(from_node_id="b1", to_node_id="b2", relation_type="calls", confidence="exact"),
        Edge(from_node_id="b2", to_node_id="b3", relation_type="calls", confidence="exact"),
        Edge(from_node_id="b1", to_node_id="b3", relation_type="calls", confidence="exact"),
        # Cross-community bridge with ambiguous confidence
        Edge(from_node_id="b1", to_node_id="a2", relation_type="calls", confidence="ambiguous"),
    ]
    for node in nodes:
        db.upsert_node(node)
    for edge in edges:
        db.upsert_edge(edge)


def test_architecture_report_determinism_and_structure(tmp_path: Path) -> None:
    db = IndexerDB(tmp_path / "vibetrace.db")
    try:
        _seed_graph(db)
        r1 = generate_architecture_report(db, root=tmp_path, top_n=5)
        r2 = generate_architecture_report(db, root=tmp_path, top_n=5)

        assert r1.model_dump() == r2.model_dump()
        assert r1.total_nodes == 6
        assert r1.total_edges == 7
        assert r1.community_count >= 2
        assert len(r1.god_nodes) > 0
        assert len(r1.bridges) > 0

        # 3-tier confidence counts are preserved end-to-end
        assert r1.confidence_counts["exact"] == 5
        assert r1.confidence_counts["inferred"] == 1
        assert r1.confidence_counts["ambiguous"] == 1

        md = format_architecture_report_md(r1)
        assert "# VibeTrace Architecture Report" in md
        assert "## Communities" in md
        assert "## God Nodes" in md
        assert "## Cross-Community Bridges" in md
        assert len(md.encode("utf-8")) <= 1500
    finally:
        db.close()


def test_token_savings_telemetry(tmp_path: Path) -> None:
    f1 = tmp_path / "mod_a.py"
    f2 = tmp_path / "mod_b.py"
    f1.write_text("x = 1\n" * 400, encoding="utf-8")
    f2.write_text("y = 2\n" * 400, encoding="utf-8")

    snippet = "def mod_a(): return 1\n"
    stats = compute_token_savings([f1, f2], snippet, root=tmp_path)

    assert stats["raw_files_count"] == 2
    assert stats["raw_tokens"] > stats["returned_tokens"]
    assert stats["saved_pct"] > 50.0
    assert stats["reduction_factor"] > 2.0
    assert estimate_tokens("") == 0

    footer = format_token_savings_line(stats)
    assert "Token savings:" in footer
    assert "2 raw files" in footer
