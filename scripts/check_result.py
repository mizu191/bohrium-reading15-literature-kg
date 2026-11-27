#!/usr/bin/env python3
"""Check result.json against case.json output_contract and task invariants.

Usage:
  python3 check_result.py --case /input/case.json --result /app/output/result.json
"""

import argparse
import json
import sys

from kg_common import dump_json, load_json

STATUSES = {"success", "partial", "unable", "refused"}
CONTRACT_KEYS = ("output_contract", "outputContract", "required_outputs", "outputs")


def field_name(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("name", "key", "field", "id", "path"):
            value = item.get(key)
            if isinstance(value, str):
                return value
    return None


def contract_fields(case):
    for container_key in CONTRACT_KEYS:
        contract = case.get(container_key)
        if contract is None:
            continue
        if isinstance(contract, list):
            names = [field_name(item) for item in contract]
            return container_key, sorted({name for name in names if name})
        if isinstance(contract, dict):
            for nested_key in ("fields", "properties"):
                nested = contract.get(nested_key)
                if isinstance(nested, dict):
                    return container_key, sorted(nested.keys())
                if isinstance(nested, list):
                    names = [field_name(item) for item in nested]
                    return container_key, sorted({name for name in names if name})
            required = contract.get("required")
            if isinstance(required, list):
                names = [field_name(item) for item in required]
                return container_key, sorted({name for name in names if name})
            direct = field_name(contract)
            if direct:
                return container_key, [direct]
            metadata = {"title", "description", "type", "additionalProperties", "$schema"}
            candidates = [key for key in contract if key not in metadata]
            if candidates and all(isinstance(contract[key], (dict, str)) for key in candidates):
                return container_key, sorted(candidates)
    return None, []


def locate_queries(result):
    candidates = [result.get("queries")]
    nested = result.get("result")
    if isinstance(nested, dict):
        candidates.append(nested.get("queries"))
    for value in candidates:
        if isinstance(value, list):
            return value
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--report")
    args = parser.parse_args()

    try:
        case = load_json(args.case)
        result = load_json(args.result)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"cannot read input: {exc}"},
                         ensure_ascii=False))
        return 2

    errors, warnings = [], []
    if not isinstance(case, dict) or not isinstance(result, dict):
        print(json.dumps({"ok": False, "error": "case and result must be JSON objects"}))
        return 1

    expected_case_id = case.get("case_id", case.get("id"))
    if expected_case_id is None:
        errors.append("case.json has no case_id or id")
    elif result.get("case_id") != expected_case_id:
        errors.append(f"result case_id must equal {expected_case_id!r}")

    contract_key, fields = contract_fields(case)
    if not fields:
        warnings.append("no machine-readable output_contract fields detected; inspect case.json manually")
    for field in fields:
        if field not in result:
            errors.append(f"missing output_contract field '{field}' from {contract_key}")
        elif result[field] is None or result[field] == "":
            errors.append(f"output_contract field '{field}' is null/empty")

    status = result.get("status")
    if status not in STATUSES:
        errors.append(f"status must be one of {sorted(STATUSES)}")
    elif status != "success" and not result.get("status_reason"):
        errors.append("non-success status requires status_reason")

    queries = locate_queries(result)
    if queries is None:
        errors.append("queries array not found at result.queries or result.result.queries")
    else:
        executed = [query for query in queries if isinstance(query, dict)
                    and query.get("command")
                    and isinstance(query.get("output"), dict)
                    and query["output"].get("ok") is True]
        if len(executed) < 3:
            errors.append(f"at least 3 executed queries required; found {len(executed)}")
        for index, query in enumerate(queries):
            if not isinstance(query, dict):
                errors.append(f"query {index} must be an object")
                continue
            if "undetermined" not in query:
                warnings.append(f"query {index} lacks undetermined array")

    for field in ("sources", "change_records"):
        if not isinstance(result.get(field), list) or not result.get(field):
            errors.append(f"{field} must be a nonempty array")
    boundaries = result.get("evidence_and_boundaries")
    if not isinstance(boundaries, dict):
        errors.append("evidence_and_boundaries object is required")
    else:
        for field in ("unreported", "uncertain", "conflicts"):
            if not isinstance(boundaries.get(field), list):
                errors.append(f"evidence_and_boundaries.{field} must be an array")

    report = {
        "ok": not errors,
        "case_id": result.get("case_id"),
        "output_contract_key": contract_key,
        "output_contract_fields": fields,
        "query_count": len(queries) if isinstance(queries, list) else 0,
        "errors": errors,
        "warnings": warnings,
    }
    if args.report:
        dump_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
