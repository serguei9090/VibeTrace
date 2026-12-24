import type { RawGraphEdge, RawGraphNode } from "../types";

export function mergeGraphNodes(
  existing: RawGraphNode[],
  incoming: RawGraphNode[]
): RawGraphNode[] {
  const byId = new Map<string, RawGraphNode>(existing.map((n) => [n.id, n]));
  for (const node of incoming) {
    const prev = byId.get(node.id);
    if (prev) {
      byId.set(node.id, {
        ...prev,
        ...node,
        docstring: node.docstring !== undefined ? node.docstring : prev.docstring,
      });
    } else {
      byId.set(node.id, node);
    }
  }
  return Array.from(byId.values());
}

export function mergeGraphEdges(
  existing: RawGraphEdge[],
  incoming: RawGraphEdge[]
): RawGraphEdge[] {
  const byKey = new Map<string, RawGraphEdge>(
    existing.map((e) => [`${e.from_node_id}-${e.to_node_id}-${e.relation_type}`, e])
  );
  for (const edge of incoming) {
    const key = `${edge.from_node_id}-${edge.to_node_id}-${edge.relation_type}`;
    if (!byKey.has(key)) {
      byKey.set(key, edge);
    }
  }
  return Array.from(byKey.values());
}

export function computeSliceSignature(nodes: RawGraphNode[], edges: RawGraphEdge[]): string {
  const nodeSig = nodes
    .map((n) => `${n.id}|${n.name}|${n.kind}|${n.file_path}|${n.start_line}:${n.end_line}`)
    .sort()
    .join(";");
  const edgeSig = edges
    .map((e) => `${e.from_node_id}->${e.to_node_id}:${e.relation_type}`)
    .sort()
    .join(";");
  return `${nodeSig}#${edgeSig}`;
}
