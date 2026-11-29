#!/usr/bin/env python3
"""Find verbatim evidence in the actual materials without inventing content.

Search the real primary/secondary paragraph text by a case-insensitive term or
look up one paragraph_id. Returned `text` is the exact flattened paragraph, so a
quote copied from it stays a true substring; use it to bind evidence or to fix a
validation failure instead of guessing a paragraph id.

Usage:
  python3 find_evidence.py --input /input --term "DFT"
  python3 find_evidence.py --input /input --source-id secondary --term "band gap"
  python3 find_evidence.py --input /input --source-id primary --paragraph-id p12
  python3 find_evidence.py --primary-material p.json --secondary-material s.json \
      --term "MAE"

Exit codes: 0 = completed (count may be 0), 1 = invalid arguments, 2 = unreadable input.
"""

import argparse
import json
import sys

from kg_common import (dump_json, extract_paragraph_report, find_named_file,
                       load_json, normalize_space)

MATERIAL_FILES = {"primary": "primary-material.json",
                  "secondary": "secondary-material.json"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", help="case input directory for automatic material lookup")
    parser.add_argument("--primary-material")
    parser.add_argument("--secondary-material")
    parser.add_argument("--source-id", choices=["primary", "secondary"],
                        help="restrict the search to one paper")
    parser.add_argument("--term", help="case-insensitive substring over flattened paragraph text")
    parser.add_argument("--paragraph-id", help="exact paragraph id to look up")
    parser.add_argument("--limit", type=int, default=20,
                        help="maximum paragraphs returned overall")
    parser.add_argument("--out", help="optional JSON output path")
    args = parser.parse_args()

    if not args.term and not args.paragraph_id:
        print(json.dumps({"ok": False, "error": "provide --term or --paragraph-id"},
                         ensure_ascii=False))
        return 1
    if args.term is not None and not args.term.strip():
        print(json.dumps({"ok": False, "error": "--term must not be blank"}, ensure_ascii=False))
        return 1

    paths = {"primary": args.primary_material, "secondary": args.secondary_material}
    if args.input:
        for source_id, filename in MATERIAL_FILES.items():
            if not paths[source_id]:
                paths[source_id] = find_named_file(args.input, filename)

    maps = {}
    warnings = []
    for source_id in ("primary", "secondary"):
        path = paths[source_id]
        if not path:
            warnings.append(f"{source_id} material unavailable")
            continue
        try:
            paragraphs, conflicts = extract_paragraph_report(load_json(path))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            warnings.append(f"cannot parse {source_id} material: {exc}")
            continue
        if conflicts:
            warnings.append(f"{source_id} material has conflicting paragraph ids: {conflicts}")
        maps[source_id] = paragraphs

    matches = []
    needle = normalize_space(args.term).casefold() if args.term else None
    for source_id in ("primary", "secondary"):
        if args.source_id and source_id != args.source_id:
            continue
        if source_id not in maps:
            continue
        paragraphs = maps[source_id]
        for paragraph_id, text in paragraphs.items():
            if args.paragraph_id is not None:
                if paragraph_id == args.paragraph_id:
                    matches.append({"source_id": source_id,
                                    "paragraph_id": paragraph_id, "text": text})
            elif needle and needle in normalize_space(text).casefold():
                matches.append({"source_id": source_id,
                                "paragraph_id": paragraph_id, "text": text})
                if len(matches) >= args.limit:
                    break
        if len(matches) >= args.limit and args.term:
            break

    report = {
        "ok": True,
        "query": {"term": args.term, "paragraph_id": args.paragraph_id,
                  "source_id": args.source_id},
        "count": len(matches),
        "matches": matches,
        "warnings": warnings,
    }
    if args.out:
        dump_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
