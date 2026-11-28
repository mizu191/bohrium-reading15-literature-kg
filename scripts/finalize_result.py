#!/usr/bin/env python3
"""Assemble result.json from a validated graph and actually executed queries.

The case's output_contract remains authoritative. Common aliases are populated
at the top level when requested; case-specific fields must be supplied through
--extra rather than guessed. Sources are hashes of files actually read.
"""

import argparse
import hashlib
import json
import os
import sys

from check_result import contract_fields, value_at_path
from kg_common import dump_json, find_named_file, load_json

INPUT_FILES = (
    ("case", "case.json"), ("task", "task.md"),
    ("corpus_manifest", "corpus-manifest.json"),
    ("material_index", "material.json"),
    ("primary_material", "primary-material.json"),
    ("secondary_material", "secondary-material.json"),
    ("secondary_publisher_xml", "secondary-publisher.xml"),
)


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_records(input_dir, case_path, graph_path):
    records = []
    seen = set()
    paths = [(case_path, "case"), (graph_path, "graph_artifact")]
    if input_dir:
        paths.extend((find_named_file(input_dir, filename), role)
                     for role, filename in INPUT_FILES)
    for path, role in paths:
        if not path or not os.path.isfile(path):
            continue
        absolute = os.path.abspath(path)
        if absolute in seen:
            continue
        seen.add(absolute)
        records.append({"role": role, "path": absolute, "sha256": file_sha256(absolute)})
    return records


def current_state_records(graph):
    """Non-success fallback only: a transparent snapshot, not claimed operations."""
    changes = [{
        "action": "current_graph_state",
        "record_origin": "derived_from_current_graph",
        "node_count": len(graph.get("nodes", [])),
        "edge_count": len(graph.get("edges", [])),
        "detail": "Counts computed mechanically for this incomplete result; not an operation history.",
    }]
    for record in graph.get("alignment", []):
        if not isinstance(record, dict):
            continue
        changes.append({
            "action": "current_alignment_state",
            "record_origin": "derived_from_current_graph",
            "stored_decision": record.get("decision"),
            "alignment_id": record.get("id"),
            "canonical_id": record.get("canonical_id"),
            "node_ids": record.get("node_ids", []),
            "detail": "Identifiers copied from the current graph; the original operation is not yet recorded.",
        })
    return changes


def set_value_at_path(result, path, value):
    parts = str(path).split(".")
    target = result
    for part in parts[:-1]:
        if not isinstance(target.get(part), dict):
            target[part] = {}
        target = target[part]
    target[parts[-1]] = value


def schema_for_field(case, field):
    """Best-effort type lookup only; never invents a scientific value."""
    for container_key in ("output_contract", "outputContract", "required_outputs", "outputs"):
        contract = case.get(container_key)
        if isinstance(contract, list):
            for item in contract:
                if isinstance(item, dict) and field in {
                        item.get(key) for key in ("name", "key", "field", "id", "path")}:
                    return item
        if not isinstance(contract, dict):
            continue
        nested = contract.get("fields", contract.get("properties"))
        if isinstance(nested, list):
            for item in nested:
                if isinstance(item, dict) and field in {
                        item.get(key) for key in ("name", "key", "field", "id", "path")}:
                    return item
        if isinstance(nested, dict) and field in nested:
            return nested[field]
        if field in contract and isinstance(contract[field], dict):
            return contract[field]
    return {}


def incomplete_placeholder(schema, reason):
    field_type = schema.get("type") if isinstance(schema, dict) else None
    if isinstance(field_type, list):
        field_type = next((item for item in field_type if item != "null"), None)
    if field_type == "array":
        return []
    if field_type == "object":
        return {}
    if field_type in {"number", "integer"}:
        return 0
    if field_type == "boolean":
        return False
    return f"not completed: {reason}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--graph", required=True)
    parser.add_argument("--queries", help="query-records.json produced by run_queries.py")
    parser.add_argument("--input", help="actual input directory for source hashes")
    parser.add_argument("--boundaries", help="JSON with unreported/uncertain/conflicts arrays")
    parser.add_argument("--changes", help="actual operation records maintained during construction")
    parser.add_argument("--evidence-report", help="validate_graph.py report; success requires ok=true")
    parser.add_argument("--extra", help="JSON object with case-specific contract fields")
    parser.add_argument("--status", choices=["success", "partial", "unable", "refused"],
                        default="success")
    parser.add_argument("--status-reason")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    try:
        case = load_json(args.case)
        graph = load_json(args.graph)
        query_payload = load_json(args.queries) if args.queries else {"queries": []}
        boundaries = load_json(args.boundaries) if args.boundaries else {}
        actual_changes = load_json(args.changes) if args.changes else None
        extra = load_json(args.extra) if args.extra else {}
        evidence = load_json(args.evidence_report) if args.evidence_report else None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"cannot read input: {exc}"},
                         ensure_ascii=False))
        return 2
    if not isinstance(query_payload, dict):
        query_payload = {"ok": False, "queries": []}
    if evidence is not None and not isinstance(evidence, dict):
        evidence = {"ok": False, "content_check_complete": False}
    if not isinstance(extra, dict) or not isinstance(boundaries, dict):
        print(json.dumps({"ok": False, "error": "--extra and --boundaries must be objects"},
                         ensure_ascii=False))
        return 1
    change_errors = []
    if actual_changes is not None and not isinstance(actual_changes, list):
        change_errors.append("--changes must be an array of objects")
        actual_changes = None
    elif actual_changes is not None:
        for index, record in enumerate(actual_changes):
            if not isinstance(record, dict):
                change_errors.append(f"change record {index} must be an object")
                continue
            for field in ("action", "target_id", "detail"):
                if not isinstance(record.get(field), str) or not record.get(field).strip():
                    change_errors.append(f"change record {index} requires nonempty '{field}'")
            if record.get("action") in {"merge", "keep_separate", "undetermined", "alignment"}:
                if not isinstance(record.get("alignment_id"), str) or not record.get("alignment_id").strip():
                    change_errors.append(f"alignment change record {index} requires nonempty 'alignment_id'")
    if change_errors:
        actual_changes = None

    queries = query_payload.get("queries", []) if isinstance(query_payload, dict) else []
    errors = list(change_errors)
    reserved = {"case_id", "status", "status_reason", "result",
                "evidence_and_boundaries", "change_records", "sources"}
    reserved_overrides = sorted(reserved.intersection(extra))
    if reserved_overrides:
        errors.append(f"--extra must not override core fields: {reserved_overrides}")
    if args.status == "success":
        if len(queries) < 3:
            errors.append("success requires at least 3 executed query records")
        if query_payload.get("ok") is not True or query_payload.get("query_count") != len(queries):
            errors.append("success requires a complete query-records payload from run_queries.py")
        current_graph_sha256 = file_sha256(args.graph)
        if query_payload.get("graph_sha256") != current_graph_sha256:
            errors.append("query records do not match the current graph; rerun run_queries.py")
        if evidence is None:
            errors.append("success requires --evidence-report from validate_graph.py")
        elif evidence.get("ok") is not True:
            errors.append("success requires an evidence report with ok=true")
        elif evidence.get("content_check_complete") is not True:
            errors.append("success requires complete content verification for every source and evidence item")
        elif evidence.get("graph_sha256") != current_graph_sha256:
            errors.append("evidence report does not match the current graph; rerun validate_graph.py")
        if not actual_changes:
            errors.append("success requires --changes with actual construction/update operations")
    if args.status != "success" and not args.status_reason:
        errors.append("non-success status requires --status-reason")

    for field in ("unreported", "uncertain", "conflicts"):
        value = boundaries.get(field, [])
        if not isinstance(value, list):
            errors.append(f"boundaries.{field} must be an array")
        boundaries[field] = value

    selected_changes = actual_changes if actual_changes is not None else current_state_records(graph)
    result = {
        "case_id": case.get("case_id", case.get("id")),
        "status": args.status,
        "status_reason": args.status_reason if args.status != "success" else None,
        "result": {"graph": graph, "queries": queries},
        "evidence_and_boundaries": boundaries,
        "change_records": selected_changes,
        "sources": source_records(args.input, args.case, args.graph),
    }
    result.update({key: value for key, value in extra.items() if key not in reserved})

    aliases = {
        "graph": graph, "knowledge_graph": graph,
        "queries": queries, "query_results": queries,
        "evidence": boundaries, "boundaries": boundaries,
        "uncertainty": boundaries.get("uncertain", []),
        "changes": result["change_records"],
        "case_id": result["case_id"], "status": args.status,
        "status_reason": result["status_reason"],
        "result": result["result"], "sources": result["sources"],
        "evidence_and_boundaries": boundaries,
        "change_records": result["change_records"],
    }
    _, fields = contract_fields(case)
    for field in fields:
        present, _ = value_at_path(result, field)
        if not present and field in aliases:
            set_value_at_path(result, field, aliases[field])
    missing = [field for field in fields if not value_at_path(result, field)[0]]
    if missing:
        if args.status == "success":
            errors.append(f"unpopulated output_contract fields: {missing}; supply them with --extra")
        else:
            for field in missing:
                set_value_at_path(result, field, incomplete_placeholder(
                    schema_for_field(case, field), args.status_reason or "not completed"))

    if errors:
        # Never leave a stale success at the requested output path. Preserve an
        # existing honest non-success result; otherwise write a new partial one.
        if os.path.exists(args.out):
            try:
                existing = load_json(args.out)
            except (OSError, UnicodeError, json.JSONDecodeError):
                existing = None
            if (isinstance(existing, dict)
                    and existing.get("status") in {"partial", "unable", "refused"}
                    and existing.get("case_id") == result.get("case_id")):
                print(json.dumps({"ok": False, "errors": errors,
                                  "preserved_non_success_result": os.path.abspath(args.out)},
                                 ensure_ascii=False, indent=2))
                return 1
        result["status"] = "partial"
        result["status_reason"] = "; ".join(errors)
        for field in ("unreported", "uncertain", "conflicts"):
            if not isinstance(result["evidence_and_boundaries"].get(field), list):
                result["evidence_and_boundaries"][field] = []
        for field in fields:
            if not value_at_path(result, field)[0]:
                set_value_at_path(result, field, incomplete_placeholder(
                    schema_for_field(case, field), result["status_reason"]))
        dump_json(args.out, result)
        print(json.dumps({"ok": False, "errors": errors,
                          "partial_result_written": os.path.abspath(args.out)},
                         ensure_ascii=False, indent=2))
        return 1
    dump_json(args.out, result)
    print(json.dumps({"ok": True, "out": os.path.abspath(args.out),
                      "contract_fields": fields, "query_count": len(queries),
                      "source_count": len(result["sources"]),
                      "change_record_count": len(result["change_records"])},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
