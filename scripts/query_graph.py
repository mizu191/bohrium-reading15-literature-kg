#!/usr/bin/env python3
"""Execute deterministic, evidence-returning queries on graph schema v2.0.

Examples:
  python3 query_graph.py --graph graph.json --query nodes --type method
  python3 query_graph.py --graph graph.json --query nodes --name "DFT"
  python3 query_graph.py --graph graph.json --query edges --type outperforms
  python3 query_graph.py --graph graph.json --query cross-paper
  python3 query_graph.py --graph graph.json --query neighbors --node n001
  python3 query_graph.py --graph graph.json --query path --from n001 --to n005

Add --out result.json to save the exact returned JSON. No third-party packages.
"""

import argparse
import json
import sys
from collections import deque

from kg_common import dump_json, load_json


def fail(message, code=2):
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
    return code


def node_index(graph):
    return {node["id"]: node for node in graph.get("nodes", [])
            if isinstance(node, dict) and "id" in node}


def sources_of(node):
    return sorted({item.get("source_id") for item in node.get("evidence", [])
                   if isinstance(item, dict) and item.get("source_id")})


def compact_node(node):
    return {
        "id": node.get("id"),
        "type": node.get("type"),
        "name": node.get("name"),
        "aliases": node.get("aliases", []),
        "source_ids": sources_of(node),
        "evidence": node.get("evidence", []),
    }


def compact_edge(edge, index):
    return {
        **edge,
        "subject_node": compact_node(index[edge["subject"]]) if edge.get("subject") in index else None,
        "object_node": compact_node(index[edge["object"]]) if edge.get("object") in index else None,
    }


def finalize(result, out=None):
    result["ok"] = True
    if "count" in result and result["count"] == 0:
        result.setdefault("undetermined", []).append(
            "查询无命中；这表示当前图谱没有满足条件的记录，不代表论文证明其不存在。")
    result.setdefault("undetermined", [])
    if out:
        dump_json(out, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def query_nodes(graph, args):
    needle = args.name.casefold() if args.name else None
    hits = []
    for node in graph.get("nodes", []):
        if args.ntype and node.get("type") != args.ntype:
            continue
        if args.source_id and args.source_id not in sources_of(node):
            continue
        names = [node.get("name", "")] + [str(a) for a in node.get("aliases", [])]
        if needle and not any(needle in name.casefold() for name in names):
            continue
        hits.append(node)
    return {
        "query": {"kind": "nodes", "type": args.ntype,
                  "source_id": args.source_id, "name": args.name},
        "count": len(hits),
        "nodes": hits,
    }


def query_edges(graph, args):
    index = node_index(graph)
    hits = []
    for edge in graph.get("edges", []):
        if args.ntype and edge.get("type") != args.ntype:
            continue
        evidence_sources = {item.get("source_id") for item in edge.get("evidence", [])
                            if isinstance(item, dict)}
        if args.source_id and args.source_id not in evidence_sources:
            continue
        if args.node and args.node not in {edge.get("subject"), edge.get("object")}:
            continue
        hits.append(edge)
    return {
        "query": {"kind": "edges", "type": args.ntype,
                  "source_id": args.source_id, "node": args.node},
        "count": len(hits),
        "edges": [compact_edge(edge, index) for edge in hits],
    }


def query_cross_paper(graph):
    index = node_index(graph)
    shared = [node for node in graph.get("nodes", []) if len(sources_of(node)) >= 2]
    relevant_alignment = []
    for record in graph.get("alignment", []):
        sources = {item.get("source_id") for item in record.get("candidates", [])
                   if isinstance(item, dict)}
        if len(sources) >= 2:
            relevant_alignment.append(record)
    return {
        "query": {"kind": "cross-paper"},
        "count": len(shared),
        "shared_nodes": [compact_node(node) for node in shared],
        "alignment": relevant_alignment,
        "undetermined": [
            f"alignment {r.get('id')}: {r.get('basis')}"
            for r in relevant_alignment if r.get("decision") == "undetermined"
        ],
        "note": "跨篇共享节点必须同时保存各篇独立证据；kept_separate 不合并，undetermined 不强行判断。",
    }


def query_neighbors(graph, args):
    index = node_index(graph)
    if args.node not in index:
        return None
    related = [edge for edge in graph.get("edges", [])
               if args.node in {edge.get("subject"), edge.get("object")}]
    neighbor_ids = set()
    for edge in related:
        neighbor_ids.update((edge.get("subject"), edge.get("object")))
    neighbor_ids.discard(args.node)
    return {
        "query": {"kind": "neighbors", "node": args.node},
        "count": len(neighbor_ids),
        "center": index[args.node],
        "neighbors": [index[node_id] for node_id in sorted(neighbor_ids)],
        "edges": [compact_edge(edge, index) for edge in related],
    }


def query_path(graph, args):
    index = node_index(graph)
    if args.src not in index or args.dst not in index:
        return None
    adjacency = {}
    for edge in graph.get("edges", []):
        adjacency.setdefault(edge["subject"], []).append(edge["object"])
        adjacency.setdefault(edge["object"], []).append(edge["subject"])
    previous = {args.src: None}
    queue = deque([args.src])
    while queue:
        current = queue.popleft()
        if current == args.dst:
            break
        for neighbor in adjacency.get(current, []):
            if neighbor not in previous:
                previous[neighbor] = current
                queue.append(neighbor)
    if args.dst not in previous:
        return {
            "query": {"kind": "path", "from": args.src, "to": args.dst},
            "count": 0,
            "found": False,
            "path_node_ids": [],
            "note": "未找到路径；不补造中间关系。",
        }
    path = [args.dst]
    while path[-1] != args.src:
        path.append(previous[path[-1]])
    path.reverse()
    path_edges = []
    for left, right in zip(path, path[1:]):
        matches = [edge for edge in graph.get("edges", [])
                   if {edge.get("subject"), edge.get("object")} == {left, right}]
        path_edges.extend(compact_edge(edge, index) for edge in matches)
    return {
        "query": {"kind": "path", "from": args.src, "to": args.dst},
        "count": len(path),
        "found": True,
        "path_node_ids": path,
        "path_nodes": [index[node_id] for node_id in path],
        "path_edges": path_edges,
        "note": "路径发现按无向连通搜索；每条边仍保留原 subject → object 方向。",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True)
    parser.add_argument("--query", required=True,
                        choices=["nodes", "edges", "cross-paper", "neighbors", "path"])
    parser.add_argument("--type", dest="ntype")
    parser.add_argument("--source-id", choices=["primary", "secondary"])
    parser.add_argument("--name", help="case-insensitive substring over name and aliases")
    parser.add_argument("--node")
    parser.add_argument("--from", dest="src")
    parser.add_argument("--to", dest="dst")
    parser.add_argument("--out")
    args = parser.parse_args()

    try:
        graph = load_json(args.graph)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return fail(f"cannot read graph: {exc}")

    if args.query == "nodes":
        result = query_nodes(graph, args)
    elif args.query == "edges":
        result = query_edges(graph, args)
    elif args.query == "cross-paper":
        result = query_cross_paper(graph)
    elif args.query == "neighbors":
        if not args.node:
            return fail("--node is required for neighbors")
        result = query_neighbors(graph, args)
        if result is None:
            return fail(f"node not found: {args.node}")
    else:
        if not args.src or not args.dst:
            return fail("--from and --to are required for path")
        result = query_path(graph, args)
        if result is None:
            missing = args.src if args.src not in node_index(graph) else args.dst
            return fail(f"node not found: {missing}")
    return finalize(result, args.out)


if __name__ == "__main__":
    sys.exit(main())
