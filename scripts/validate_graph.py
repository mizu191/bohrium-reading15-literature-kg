#!/usr/bin/env python3
"""Validate graph structure and verify every quote against actual source text.

Usage:
  python3 validate_graph.py --graph graph.json
  python3 validate_graph.py --graph graph.json --input /input --report evidence-report.json

Exit codes: 0 = no errors, 1 = validation errors, 2 = unreadable input.
Without --input/material paths, structural checks still run and the report
explicitly warns that verbatim evidence was not checked.
"""

import argparse
import hashlib
import json
import os
import re
import sys

from kg_common import (dump_json, extract_paragraph_report, find_named_file,
                       load_json, normalize_space, strip_accidental_source_prefix)

ENTITY_TYPES = {"researcher", "material", "method", "task", "metric", "conclusion"}
RELATION_TYPES = {"uses", "evaluates", "compares", "outperforms", "achieves",
                  "supports", "contradicts", "measures"}
MENTION_TYPES = {"self_stated", "cited_other", "review_synthesis"}
DECISIONS = {"merged", "kept_separate", "undetermined"}
CONFIDENCE = {"high", "medium", "low"}
EVIDENCE_STRENGTH = {"direct", "indirect"}
SOURCE_IDS = {"primary", "secondary"}
CONDITION_REQUIRED = {"outperforms", "achieves", "contradicts"}
RELATION_ENDPOINTS = {
    "uses": ({"researcher", "method", "task"}, {"method", "material", "task"}),
    "evaluates": ({"method"}, {"task", "material"}),
    "compares": ({"method", "material"}, {"method", "material"}),
    "outperforms": ({"method", "material"}, {"method", "material"}),
    "achieves": ({"method"}, {"metric"}),
    "supports": ({"conclusion"}, {"conclusion"}),
    "contradicts": ({"conclusion"}, {"conclusion"}),
    "measures": ({"metric"}, {"task", "material"}),
}
NODE_REQUIRED = ["id", "type", "name", "aliases", "evidence", "confidence"]
EDGE_REQUIRED = ["id", "type", "subject", "object", "condition",
                 "evidence_strength", "evidence", "confidence"]
ALIGN_REQUIRED = ["id", "decision", "canonical_id", "node_ids",
                  "candidates", "basis", "confidence"]
EVIDENCE_REQUIRED = ["source_id", "paragraph_id", "quote"]
MATERIAL_FILES = {"primary": "primary-material.json",
                  "secondary": "secondary-material.json"}
ID_PATTERNS = {"node": re.compile(r"^n[0-9]{3,}$"),
               "edge": re.compile(r"^e[0-9]{3,}$"),
               "alignment": re.compile(r"^a[0-9]{3,}$")}


def evidence_key(item):
    return (item.get("source_id"), item.get("paragraph_id"),
            normalize_space(item.get("quote", "")))


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True)
    parser.add_argument("--input", help="case input directory for automatic material lookup")
    parser.add_argument("--primary-material")
    parser.add_argument("--secondary-material")
    parser.add_argument("--report", help="optional JSON report path")
    args = parser.parse_args()

    try:
        graph = load_json(args.graph)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"cannot read graph: {exc}"},
                         ensure_ascii=False))
        return 2

    errors, warnings = [], []
    graph_sha256 = file_sha256(args.graph)
    evidence_checked = 0
    exact_evidence_checked = 0
    if not isinstance(graph, dict):
        report = {"ok": False, "errors": ["graph root must be an object"], "warnings": []}
        print(json.dumps(report, ensure_ascii=False))
        return 1

    papers = graph.get("papers", [])
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    alignment = graph.get("alignment", [])
    if graph.get("schema_version") != "2.0":
        errors.append("schema_version must be '2.0'")
    if not isinstance(papers, list) or not papers:
        errors.append("papers must be a nonempty array")
        papers = []
    elif len(papers) > 2:
        errors.append("papers must contain at most primary and secondary")
    if not isinstance(nodes, list):
        errors.append("nodes must be an array")
        nodes = []
    if not isinstance(edges, list):
        errors.append("edges must be an array")
        edges = []
    if not isinstance(alignment, list):
        errors.append("alignment must be an array")
        alignment = []

    declared_sources = set()
    for paper in papers:
        if not isinstance(paper, dict):
            errors.append("papers[] entries must be objects")
            continue
        for field in ("source_id", "title", "doi", "authors", "license", "role"):
            if field not in paper:
                errors.append(f"paper missing field '{field}'")
        source_id = paper.get("source_id")
        if source_id not in SOURCE_IDS:
            errors.append(f"paper has invalid source_id '{source_id}'")
        if source_id in declared_sources:
            errors.append(f"duplicate paper source_id '{source_id}'")
        declared_sources.add(source_id)
        if paper.get("role") != source_id:
            errors.append(f"paper {source_id} role must match source_id")

    def check_evidence(owner, items, require_mention=False):
        if not isinstance(items, list) or not items:
            errors.append(f"{owner} evidence must be a nonempty array")
            return
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                errors.append(f"{owner} evidence entries must be objects")
                continue
            for field in EVIDENCE_REQUIRED:
                if field not in item or item[field] in (None, ""):
                    errors.append(f"{owner} evidence missing/empty '{field}'")
            if item.get("source_id") not in SOURCE_IDS:
                errors.append(f"{owner} evidence has invalid source_id '{item.get('source_id')}'")
            elif declared_sources and item.get("source_id") not in declared_sources:
                errors.append(f"{owner} evidence source_id not declared in papers[]")
            if require_mention and item.get("mention_type") not in MENTION_TYPES:
                errors.append(f"{owner} evidence has invalid mention_type '{item.get('mention_type')}'")
            key = evidence_key(item)
            if key in seen:
                warnings.append(f"{owner} contains duplicate evidence at {key[:2]}")
            seen.add(key)

    node_by_id = {}
    for node in nodes:
        if not isinstance(node, dict):
            errors.append("nodes[] contains a non-object")
            continue
        for field in NODE_REQUIRED:
            if field not in node:
                errors.append(f"node {node.get('id', '<no id>')} missing field '{field}'")
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id:
            errors.append("node missing id")
            continue
        if not ID_PATTERNS["node"].fullmatch(node_id):
            errors.append(f"node id '{node_id}' must match n followed by at least 3 digits")
        if node_id in node_by_id:
            errors.append(f"duplicate node id: {node_id}")
        node_by_id[node_id] = node
        if node.get("type") not in ENTITY_TYPES:
            errors.append(f"node {node_id} invalid type '{node.get('type')}'")
        if not node.get("name"):
            errors.append(f"node {node_id} has empty name")
        if not isinstance(node.get("aliases"), list):
            errors.append(f"node {node_id} aliases must be an array")
        else:
            folded = [str(alias).casefold() for alias in node.get("aliases", [])]
            if len(folded) != len(set(folded)):
                warnings.append(f"node {node_id} contains duplicate aliases")
            if node.get("name", "").casefold() in folded:
                warnings.append(f"node {node_id} repeats its canonical name in aliases")
        if node.get("confidence") not in CONFIDENCE:
            errors.append(f"node {node_id} invalid confidence '{node.get('confidence')}'")
        check_evidence(f"node {node_id}", node.get("evidence"), require_mention=True)

    edge_ids = set()
    for edge in edges:
        if not isinstance(edge, dict):
            errors.append("edges[] contains a non-object")
            continue
        for field in EDGE_REQUIRED:
            if field not in edge:
                errors.append(f"edge {edge.get('id', '<no id>')} missing field '{field}'")
        edge_id = edge.get("id")
        if not isinstance(edge_id, str) or not edge_id:
            errors.append("edge missing id")
            continue
        if not ID_PATTERNS["edge"].fullmatch(edge_id):
            errors.append(f"edge id '{edge_id}' must match e followed by at least 3 digits")
        if edge_id in edge_ids:
            errors.append(f"duplicate edge id: {edge_id}")
        edge_ids.add(edge_id)
        relation = edge.get("type")
        if relation not in RELATION_TYPES:
            errors.append(f"edge {edge_id} invalid type '{relation}'")
        subject, object_id = edge.get("subject"), edge.get("object")
        if subject not in node_by_id:
            errors.append(f"edge {edge_id} subject '{subject}' not found")
        if object_id not in node_by_id:
            errors.append(f"edge {edge_id} object '{object_id}' not found")
        if subject == object_id:
            errors.append(f"edge {edge_id} is a self-loop")
        if relation in RELATION_ENDPOINTS and subject in node_by_id and object_id in node_by_id:
            allowed_subject, allowed_object = RELATION_ENDPOINTS[relation]
            actual_subject = node_by_id[subject].get("type")
            actual_object = node_by_id[object_id].get("type")
            if actual_subject not in allowed_subject or actual_object not in allowed_object:
                errors.append(
                    f"edge {edge_id} {relation} endpoint types invalid: "
                    f"{actual_subject} -> {actual_object}")
        if relation in CONDITION_REQUIRED and not edge.get("condition"):
            errors.append(f"edge {edge_id} {relation} requires a nonempty condition")
        if relation == "achieves" and edge.get("condition") and not re.search(r"[0-9]", str(edge["condition"])):
            errors.append(f"edge {edge_id} achieves condition must retain the original numeric result")
        if edge.get("evidence_strength") not in EVIDENCE_STRENGTH:
            errors.append(f"edge {edge_id} invalid evidence_strength")
        if edge.get("confidence") not in CONFIDENCE:
            errors.append(f"edge {edge_id} invalid confidence")
        check_evidence(f"edge {edge_id}", edge.get("evidence"))

    alignment_ids = set()
    for record in alignment:
        if not isinstance(record, dict):
            errors.append("alignment[] contains a non-object")
            continue
        for field in ALIGN_REQUIRED:
            if field not in record:
                errors.append(f"alignment {record.get('id', '<no id>')} missing field '{field}'")
        alignment_id = record.get("id")
        if not isinstance(alignment_id, str) or not alignment_id:
            errors.append("alignment missing id")
            continue
        if not ID_PATTERNS["alignment"].fullmatch(alignment_id):
            errors.append(f"alignment id '{alignment_id}' must match a followed by at least 3 digits")
        if alignment_id in alignment_ids:
            errors.append(f"duplicate alignment id: {alignment_id}")
        alignment_ids.add(alignment_id)
        decision = record.get("decision")
        if decision not in DECISIONS:
            errors.append(f"alignment {alignment_id} invalid decision '{decision}'")
        node_ids = record.get("node_ids", [])
        candidates = record.get("candidates", [])
        if not isinstance(node_ids, list) or not node_ids:
            errors.append(f"alignment {alignment_id} node_ids must be nonempty")
            node_ids = []
        for node_id in node_ids:
            if node_id not in node_by_id:
                errors.append(f"alignment {alignment_id} node_id '{node_id}' not found")
        if not isinstance(candidates, list) or len(candidates) < 2:
            errors.append(f"alignment {alignment_id} needs at least two candidates")
            candidates = []
        for index, candidate in enumerate(candidates):
            if not isinstance(candidate, dict) or not candidate.get("name"):
                errors.append(f"alignment {alignment_id} candidate {index} missing name")
            check_evidence(f"alignment {alignment_id} candidate {index}", [candidate])
        candidate_sources = {candidate.get("source_id") for candidate in candidates
                             if isinstance(candidate, dict)}
        if len(candidate_sources) < 2:
            warnings.append(f"alignment {alignment_id} candidates do not span two papers")
        if not record.get("basis"):
            errors.append(f"alignment {alignment_id} missing basis")
        if record.get("confidence") not in CONFIDENCE:
            errors.append(f"alignment {alignment_id} invalid confidence")

        canonical_id = record.get("canonical_id")
        if decision == "merged":
            if canonical_id not in node_by_id:
                errors.append(f"alignment {alignment_id} merged canonical_id not found")
            if node_ids != [canonical_id]:
                errors.append(f"alignment {alignment_id} merged node_ids must be [canonical_id]")
            if canonical_id in node_by_id:
                canonical = node_by_id[canonical_id]
                canonical_names = {canonical.get("name", "").casefold()}
                canonical_names.update(str(a).casefold() for a in canonical.get("aliases", []))
                canonical_evidence = {evidence_key(e) for e in canonical.get("evidence", [])}
                canonical_sources = {e.get("source_id") for e in canonical.get("evidence", [])}
                for index, candidate in enumerate(candidates):
                    if str(candidate.get("name", "")).casefold() not in canonical_names:
                        errors.append(
                            f"alignment {alignment_id} candidate {index} name not preserved in canonical aliases")
                    if evidence_key(candidate) not in canonical_evidence:
                        errors.append(
                            f"alignment {alignment_id} candidate {index} evidence not preserved in canonical node")
                    if candidate.get("source_id") not in canonical_sources:
                        errors.append(
                            f"alignment {alignment_id} candidate {index} source missing from canonical node")
        else:
            if canonical_id is not None:
                errors.append(f"alignment {alignment_id} non-merged canonical_id must be null")
            if len(node_ids) < 2:
                errors.append(f"alignment {alignment_id} non-merged node_ids needs at least two nodes")
            retained_names = set()
            for node_id in node_ids:
                if node_id in node_by_id:
                    retained = node_by_id[node_id]
                    retained_names.add(str(retained.get("name", "")).casefold())
                    retained_names.update(str(alias).casefold()
                                          for alias in retained.get("aliases", []))
            for index, candidate in enumerate(candidates):
                if str(candidate.get("name", "")).casefold() not in retained_names:
                    errors.append(f"alignment {alignment_id} candidate {index} name not linked to retained node_ids")

    # Verify exact paragraph IDs and verbatim quotes when actual materials exist.
    evidence_items_total = 0
    for node in nodes:
        if isinstance(node, dict) and isinstance(node.get("evidence"), list):
            evidence_items_total += len(node["evidence"])
    for edge in edges:
        if isinstance(edge, dict) and isinstance(edge.get("evidence"), list):
            evidence_items_total += len(edge["evidence"])
    for record in alignment:
        if isinstance(record, dict) and isinstance(record.get("candidates"), list):
            evidence_items_total += len(record["candidates"])

    material_paths = {
        "primary": args.primary_material,
        "secondary": args.secondary_material,
    }
    if args.input:
        for source_id, filename in MATERIAL_FILES.items():
            if not material_paths[source_id]:
                material_paths[source_id] = find_named_file(args.input, filename)

    paragraph_maps = {}
    for source_id, path in material_paths.items():
        if not path:
            warnings.append(f"{source_id} material unavailable; its quotes were not content-checked")
            continue
        try:
            paragraphs, conflicts = extract_paragraph_report(load_json(path))
            paragraph_maps[source_id] = paragraphs
            if conflicts:
                errors.append(f"{source_id} material has conflicting paragraph IDs: {conflicts}")
            if not paragraphs:
                warnings.append(f"no paragraph-like objects recognized in {path}")
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            warnings.append(f"cannot parse {source_id} material for evidence check: {exc}")
    if not paragraph_maps:
        warnings.append("verbatim evidence check not run; provide --input or material paths")

    def verify_quote(owner, item):
        nonlocal evidence_checked, exact_evidence_checked
        source_id = item.get("source_id")
        paragraph_id = item.get("paragraph_id")
        quote = item.get("quote")
        if source_id not in paragraph_maps or not paragraph_id or not quote:
            return
        paragraphs = paragraph_maps[source_id]
        text = paragraphs.get(paragraph_id)
        if text is None:
            raw_id = strip_accidental_source_prefix(paragraph_id, source_id)
            if raw_id in paragraphs:
                errors.append(
                    f"{owner} paragraph_id '{paragraph_id}' must use raw JATS id '{raw_id}'")
                text = paragraphs[raw_id]
            else:
                errors.append(f"{owner} paragraph_id '{paragraph_id}' not found in {source_id} material")
                return
        evidence_checked += 1
        if quote in text:
            exact_evidence_checked += 1
        elif normalize_space(quote) in normalize_space(text):
            warnings.append(f"{owner} quote matches only after whitespace normalization; prefer exact source whitespace")
        else:
            errors.append(f"{owner} quote is not a verbatim substring of {source_id}:{paragraph_id}")

    for node in nodes:
        if isinstance(node, dict):
            for item in node.get("evidence", []) if isinstance(node.get("evidence"), list) else []:
                if isinstance(item, dict):
                    verify_quote(f"node {node.get('id')}", item)
            evidence_items = node.get("evidence", []) if isinstance(node.get("evidence"), list) else []
            names = [node.get("name", "")] + [str(a) for a in node.get("aliases", [])]
            combined_quotes = " ".join(item.get("quote", "") for item in evidence_items
                                       if isinstance(item, dict)).casefold()
            if names and not any(name and str(name).casefold() in combined_quotes for name in names):
                warnings.append(f"node {node.get('id')} name/aliases not visible in its evidence quotes")
    for edge in edges:
        if isinstance(edge, dict):
            for item in edge.get("evidence", []) if isinstance(edge.get("evidence"), list) else []:
                if isinstance(item, dict):
                    verify_quote(f"edge {edge.get('id')}", item)
    for record in alignment:
        if isinstance(record, dict):
            for index, item in enumerate(record.get("candidates", []) if isinstance(record.get("candidates"), list) else []):
                if isinstance(item, dict):
                    verify_quote(f"alignment {record.get('id')} candidate {index}", item)

    if not nodes:
        warnings.append("graph has zero nodes")
    if not edges:
        warnings.append("graph has zero edges")
    if len(declared_sources) > 1 and not alignment:
        warnings.append("two papers declared but no cross-paper alignment decisions recorded")
    for node in nodes:
        if isinstance(node, dict) and node.get("confidence") == "low":
            warnings.append(f"low-confidence node {node.get('id')} ({node.get('name')})")

    content_check_complete = (bool(evidence_items_total)
                              and bool(declared_sources)
                              and set(paragraph_maps) == declared_sources
                              and evidence_checked == evidence_items_total)
    if declared_sources and set(paragraph_maps) != declared_sources:
        missing = sorted(declared_sources - set(paragraph_maps))
        warnings.append(f"content verification incomplete; sources without recognized paragraphs: {missing}")
    if evidence_checked != evidence_items_total:
        warnings.append(f"only {evidence_checked}/{evidence_items_total} evidence items reached content verification")

    report = {
        "ok": not errors,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "alignment_count": len(alignment),
        "graph_sha256": graph_sha256,
        "evidence_items_total": evidence_items_total,
        "evidence_quotes_checked": evidence_checked,
        "exact_whitespace_quotes_checked": exact_evidence_checked,
        "content_checked_sources": sorted(paragraph_maps),
        "content_check_complete": content_check_complete,
        "verification_status": "complete" if content_check_complete else "incomplete",
        "errors": errors,
        "warnings": warnings,
    }
    if args.report:
        dump_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
