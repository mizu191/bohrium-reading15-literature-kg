#!/usr/bin/env python3
"""Append one actual construction/update operation to change-records.json."""

import argparse
import json
import os
import sys

from kg_common import dump_json, load_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True)
    parser.add_argument("--action", required=True,
                        help="for example add_node, add_edge, merge, keep_separate, conflict, fix")
    parser.add_argument("--target-id", required=True)
    parser.add_argument("--detail", required=True)
    parser.add_argument("--alignment-id")
    parser.add_argument("--source-id", action="append", choices=["primary", "secondary"])
    args = parser.parse_args()

    records = []
    if os.path.exists(args.file):
        try:
            records = load_json(args.file)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(json.dumps({"ok": False, "error": f"cannot read change records: {exc}"},
                             ensure_ascii=False))
            return 2
    if not isinstance(records, list) or not all(isinstance(item, dict) for item in records):
        print(json.dumps({"ok": False, "error": "change record file must contain an array of objects"},
                         ensure_ascii=False))
        return 1

    used_ids = {record.get("id") for record in records}
    number = len(records) + 1
    while f"c{number:03d}" in used_ids:
        number += 1
    record = {"id": f"c{number:03d}", "action": args.action,
              "target_id": args.target_id, "detail": args.detail}
    if args.alignment_id:
        record["alignment_id"] = args.alignment_id
    if args.source_id:
        record["source_ids"] = args.source_id
    records.append(record)
    dump_json(args.file, records)
    print(json.dumps({"ok": True, "record": record, "change_record_count": len(records)},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
