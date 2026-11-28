#!/usr/bin/env python3
"""Execute at least three real graph queries and save their exact outputs.

A query plan is a JSON array. Each item accepts id, intent, kind and the same
filters as query_graph.py: type, source_id, name, node, from and to.
Without --plan, three non-fabricated queries are derived from the actual graph.
"""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
from collections import Counter

from kg_common import dump_json, load_json


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def default_plan(graph):
    node_types = Counter(node.get("type") for node in graph.get("nodes", [])
                         if isinstance(node, dict) and node.get("type"))
    edge_types = Counter(edge.get("type") for edge in graph.get("edges", [])
                         if isinstance(edge, dict) and edge.get("type"))
    node_type = node_types.most_common(1)[0][0] if node_types else None
    edge_type = edge_types.most_common(1)[0][0] if edge_types else None
    return [
        {"id": "q1", "kind": "nodes", "type": node_type,
         "intent": "检索实际图谱中的主要实体类型及其逐字证据"},
        {"id": "q2", "kind": "edges", "type": edge_type,
         "intent": "检索实际图谱中的主要关系类型、方向、条件和证据"},
        {"id": "q3", "kind": "cross-paper",
         "intent": "核查跨篇共享节点、合并、保留分离和无法判断记录"},
    ]


def build_command(script, graph_path, output_path, item):
    command = [sys.executable, script, "--graph", os.path.abspath(graph_path),
               "--query", item["kind"], "--out", output_path]
    options = (("type", "--type"), ("source_id", "--source-id"),
               ("name", "--name"), ("node", "--node"),
               ("from", "--from"), ("to", "--to"))
    for key, flag in options:
        value = item.get(key)
        if value not in (None, ""):
            command.extend((flag, str(value)))
    return command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--plan", help="optional query-plan JSON; otherwise derive 3 queries")
    parser.add_argument("--records", help="default: OUT_DIR/query-records.json")
    args = parser.parse_args()

    try:
        graph = load_json(args.graph)
        plan = load_json(args.plan) if args.plan else default_plan(graph)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"cannot read input: {exc}"},
                         ensure_ascii=False))
        return 2
    if not isinstance(plan, list) or len(plan) < 3:
        print(json.dumps({"ok": False, "error": "query plan must contain at least 3 items"},
                         ensure_ascii=False))
        return 1
    graph_sha256 = file_sha256(args.graph)

    os.makedirs(args.out_dir, exist_ok=True)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "query_graph.py")
    records = []
    for index, item in enumerate(plan, 1):
        if not isinstance(item, dict) or item.get("kind") not in {
                "nodes", "edges", "cross-paper", "neighbors", "path"}:
            print(json.dumps({"ok": False, "error": f"invalid query plan item {index}"},
                             ensure_ascii=False))
            return 1
        query_id = str(item.get("id") or f"q{index}")
        output_path = os.path.join(args.out_dir, f"query-{index}.json")
        command = build_command(script, args.graph, output_path, item)
        with open(os.devnull, "w") as null_output:
            completed = subprocess.run(command, stdout=null_output, check=False)
        if completed.returncode != 0:
            print(json.dumps({"ok": False, "error": f"query {query_id} failed",
                              "command": shlex.join(command)}, ensure_ascii=False))
            return completed.returncode
        try:
            output = load_json(output_path)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(json.dumps({"ok": False, "error": f"cannot read query output: {exc}"},
                             ensure_ascii=False))
            return 2
        records.append({
            "id": query_id,
            "kind": item["kind"],
            "intent": item.get("intent") or output.get("answer", "执行图谱查询"),
            "command": shlex.join(command),
            "output": output,
            "answer": output.get("answer", "查询已执行；详见完整结构化输出。"),
            "undetermined": output.get("undetermined", []),
        })

    records_path = args.records or os.path.join(args.out_dir, "query-records.json")
    if file_sha256(args.graph) != graph_sha256:
        print(json.dumps({"ok": False, "error": "graph changed during query execution; rerun all queries"},
                         ensure_ascii=False))
        return 1
    payload = {"ok": True, "query_count": len(records), "graph_sha256": graph_sha256,
               "queries": records}
    dump_json(records_path, payload)
    print(json.dumps({"ok": True, "query_count": len(records),
                      "graph_sha256": graph_sha256,
                      "records": os.path.abspath(records_path),
                      "counts": [record["output"].get("count") for record in records]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
