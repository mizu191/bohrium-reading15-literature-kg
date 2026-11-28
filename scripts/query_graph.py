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
from collections import Counter, deque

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


def attach_subgraph(result, graph, node_ids, selected_edges=None):
    """Attach an inspectable result subgraph and deduplicated supporting evidence."""
    index = node_index(graph)
    node_ids = [node_id for node_id in dict.fromkeys(node_ids) if node_id in index]
    node_set = set(node_ids)
    if selected_edges is None:
        selected_edges = [edge for edge in graph.get("edges", [])
                          if edge.get("subject") in node_set and edge.get("object") in node_set]
    edge_ids = {edge.get("id") for edge in selected_edges}
    for edge in selected_edges:
        for endpoint in (edge.get("subject"), edge.get("object")):
            if endpoint in index and endpoint not in node_set:
                node_ids.append(endpoint)
                node_set.add(endpoint)
    evidence = []
    seen = set()
    for owner in [index[node_id] for node_id in node_ids] + list(selected_edges):
        for item in owner.get("evidence", []):
            if not isinstance(item, dict):
                continue
            key = (item.get("source_id"), item.get("paragraph_id"),
                   item.get("quote"), item.get("mention_type"))
            if key not in seen:
                seen.add(key)
                evidence.append(item)
    result["subgraph"] = {
        "nodes": [index[node_id] for node_id in node_ids],
        "edges": [edge for edge in graph.get("edges", []) if edge.get("id") in edge_ids],
    }
    result["evidence"] = evidence
    return result


def derive_answer(result):
    kind = result.get("query", {}).get("kind")
    count = result.get("count", 0)
    if kind == "nodes":
        names = [node.get("name") for node in result.get("nodes", [])]
        suffix = "、".join(names[:8]) + ("等" if len(names) > 8 else "")
        return f"命中 {count} 个实体节点" + (f"：{suffix}。" if names else "。") + "完整证据见 evidence 与 subgraph。"
    if kind == "edges":
        descriptions = []
        for edge in result.get("edges", [])[:8]:
            subject = (edge.get("subject_node") or {}).get("name", edge.get("subject"))
            object_name = (edge.get("object_node") or {}).get("name", edge.get("object"))
            descriptions.append(f"{subject} —{edge.get('type')}→ {object_name}")
        suffix = "；".join(descriptions) + ("等" if len(result.get("edges", [])) > 8 else "")
        return f"命中 {count} 条关系" + (f"：{suffix}。" if descriptions else "。") + "方向、条件和证据均未改写。"
    if kind == "cross-paper":
        decisions = Counter(record.get("decision") for record in result.get("alignment", []))
        return (f"发现 {count} 个具有跨篇证据的共享节点；对齐记录中 merged={decisions.get('merged', 0)}、"
                f"kept_separate={decisions.get('kept_separate', 0)}、"
                f"undetermined={decisions.get('undetermined', 0)}。不同对象和未决项未被强制合并。")
    if kind == "neighbors":
        center = result.get("center", {}).get("name", result.get("query", {}).get("node"))
        return f"节点 {center} 命中 {count} 个邻居；相连边及其证据已完整返回。"
    if kind == "path":
        if result.get("found"):
            return "找到路径：" + " → ".join(node.get("name", node.get("id", ""))
                                             for node in result.get("path_nodes", [])) + "。"
        return "当前图中未找到路径；不补造中间关系。"
    return "查询已执行；结果、证据和无法确定项见结构化输出。"


def finalize(result, out=None):
    result["answer"] = derive_answer(result)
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
    result = {
        "query": {"kind": "nodes", "type": args.ntype,
                  "source_id": args.source_id, "name": args.name},
        "count": len(hits),
        "nodes": hits,
    }
    return attach_subgraph(result, graph, [node.get("id") for node in hits])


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
    result = {
        "query": {"kind": "edges", "type": args.ntype,
                  "source_id": args.source_id, "node": args.node},
        "count": len(hits),
        "edges": [compact_edge(edge, index) for edge in hits],
    }
    node_ids = [endpoint for edge in hits for endpoint in (edge.get("subject"), edge.get("object"))]
    return attach_subgraph(result, graph, node_ids, hits)


def query_cross_paper(graph):
    index = node_index(graph)
    shared = [node for node in graph.get("nodes", []) if len(sources_of(node)) >= 2]
    relevant_alignment = []
    for record in graph.get("alignment", []):
        sources = {item.get("source_id") for item in record.get("candidates", [])
                   if isinstance(item, dict)}
        if len(sources) >= 2:
            relevant_alignment.append(record)
    result = {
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
    node_ids = [node.get("id") for node in shared]
    for record in relevant_alignment:
        node_ids.extend(record.get("node_ids", []))
    return attach_subgraph(result, graph, node_ids)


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
    result = {
        "query": {"kind": "neighbors", "node": args.node},
        "count": len(neighbor_ids),
        "center": index[args.node],
        "neighbors": [index[node_id] for node_id in sorted(neighbor_ids)],
        "edges": [compact_edge(edge, index) for edge in related],
    }
    return attach_subgraph(result, graph, [args.node] + sorted(neighbor_ids), related)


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
        result = {
            "query": {"kind": "path", "from": args.src, "to": args.dst},
            "count": 0,
            "found": False,
            "path_node_ids": [],
            "note": "未找到路径；不补造中间关系。",
        }
        return attach_subgraph(result, graph, [], [])
    path = [args.dst]
    while path[-1] != args.src:
        path.append(previous[path[-1]])
    path.reverse()
    path_edges = []
    for left, right in zip(path, path[1:]):
        matches = [edge for edge in graph.get("edges", [])
                   if {edge.get("subject"), edge.get("object")} == {left, right}]
        path_edges.extend(compact_edge(edge, index) for edge in matches)
    result = {
        "query": {"kind": "path", "from": args.src, "to": args.dst},
        "count": len(path),
        "found": True,
        "path_node_ids": path,
        "path_nodes": [index[node_id] for node_id in path],
        "path_edges": path_edges,
        "note": "路径发现按无向连通搜索；每条边仍保留原 subject → object 方向。",
    }
    path_edge_ids = {edge.get("id") for edge in path_edges}
    selected = [edge for edge in graph.get("edges", []) if edge.get("id") in path_edge_ids]
    return attach_subgraph(result, graph, path, selected)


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
