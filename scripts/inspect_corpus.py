#!/usr/bin/env python3
"""Inventory actual corpus files and paragraph IDs without inventing content.

Usage:
  python3 inspect_corpus.py --input /input --out /app/work/corpus-index.json
"""

import argparse
import json
import os
import sys

from kg_common import (dump_json, extract_paragraph_report, find_named_file,
                       load_json)

MATERIAL_FILES = {
    "primary": "primary-material.json",
    "secondary": "secondary-material.json",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="input file or directory")
    parser.add_argument("--out", required=True, help="output index JSON")
    parser.add_argument("--export-dir", help="write source-tagged plain text and paragraph JSON here")
    args = parser.parse_args()

    if not os.path.exists(args.input):
        print(json.dumps({"ok": False, "error": f"input not found: {args.input}"},
                         ensure_ascii=False))
        return 2

    report = {
        "ok": True,
        "input": os.path.abspath(args.input),
        "case_json": find_named_file(args.input, "case.json"),
        "task_md": find_named_file(args.input, "task.md"),
        "corpus_manifest": find_named_file(args.input, "corpus-manifest.json"),
        "material_index": find_named_file(args.input, "material.json"),
        "secondary_publisher_xml": find_named_file(args.input, "secondary-publisher.xml"),
        "materials": {},
        "warnings": [],
    }

    for source_id, filename in MATERIAL_FILES.items():
        path = find_named_file(args.input, filename)
        entry = {"expected_filename": filename, "path": path, "found": path is not None}
        if path is None:
            report["warnings"].append(f"missing material: {filename}")
        else:
            try:
                document = load_json(path)
                paragraphs, conflicts = extract_paragraph_report(document)
                entry.update({
                    "paragraph_count": len(paragraphs),
                    "paragraph_ids": list(paragraphs.keys()),
                    "duplicate_id_conflicts": conflicts,
                    "nonempty": bool(paragraphs),
                })
                if args.export_dir:
                    os.makedirs(args.export_dir, exist_ok=True)
                    text_path = os.path.join(args.export_dir, source_id + ".txt")
                    json_path = os.path.join(args.export_dir, source_id + "-paragraphs.json")
                    with open(text_path, "w", encoding="utf-8", newline="\n") as handle:
                        handle.write(f"source_id: {source_id}\nsource_file: {os.path.abspath(path)}\n\n")
                        for paragraph_id, text in paragraphs.items():
                            handle.write(f"[{paragraph_id}] {text}\n\n")
                    dump_json(json_path, {
                        "source_id": source_id,
                        "source_file": os.path.abspath(path),
                        "paragraphs": [{"paragraph_id": paragraph_id, "text": text}
                                       for paragraph_id, text in paragraphs.items()],
                    })
                    entry["exported_text"] = os.path.abspath(text_path)
                    entry["exported_paragraphs"] = os.path.abspath(json_path)
                if not paragraphs:
                    report["warnings"].append(
                        f"no paragraph-like objects found in {filename}; inspect its actual JSON shape")
                if conflicts:
                    report["warnings"].append(
                        f"conflicting duplicate paragraph IDs in {filename}: {conflicts}")
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                entry["read_error"] = str(exc)
                report["warnings"].append(f"cannot parse {filename}: {exc}")
        report["materials"][source_id] = entry

    if report["case_json"] is None:
        report["warnings"].append("missing case.json")
    if report["task_md"] is None:
        report["warnings"].append("missing task.md")
    if report["corpus_manifest"] is None:
        report["warnings"].append("missing corpus-manifest.json")

    dump_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
