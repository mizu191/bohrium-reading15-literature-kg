#!/usr/bin/env python3
"""Shared, dependency-free helpers for corpus and evidence handling."""

import json
import os

ID_KEYS = ("paragraph_id", "paragraphId", "jats_id", "jatsId", "pid", "id")
TEXT_KEYS = ("text", "content", "paragraph", "body", "value")


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def dump_json(path, value):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def flatten_text(value):
    """Flatten JATS-like text containers without inferring missing content."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        return " ".join(part for part in (flatten_text(v) for v in value) if part)
    if isinstance(value, dict):
        preferred = []
        for key in ("text", "#text", "content", "value", "body"):
            if key in value:
                preferred.append(flatten_text(value[key]))
        if preferred:
            return " ".join(part for part in preferred if part)
        return " ".join(part for part in (flatten_text(v) for v in value.values()) if part)
    return ""


def normalize_space(text):
    return " ".join(str(text).split())


def _first_present(mapping, keys):
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return None


def extract_paragraphs(document):
    """Return {paragraph_id: text} from common JATS/JSON export shapes.

    A paragraph-like object must expose both an identifier and textual content.
    Nested lists/dicts are traversed. Later duplicates with identical text are
    ignored; conflicting duplicates are retained with an error marker by the
    caller through the companion extract_paragraph_report function.
    """
    return extract_paragraph_report(document)[0]


def extract_paragraph_report(document):
    paragraphs = {}
    conflicts = []

    def visit(value):
        if isinstance(value, list):
            for item in value:
                visit(item)
            return
        if not isinstance(value, dict):
            return

        raw_id = _first_present(value, ID_KEYS)
        raw_text = _first_present(value, TEXT_KEYS)
        if raw_id is not None and raw_text is not None:
            paragraph_id = str(raw_id).strip()
            text = flatten_text(raw_text).strip()
            if paragraph_id and text:
                if paragraph_id in paragraphs and paragraphs[paragraph_id] != text:
                    conflicts.append(paragraph_id)
                else:
                    paragraphs[paragraph_id] = text
        for item in value.values():
            if isinstance(item, (dict, list)):
                visit(item)

    visit(document)
    return paragraphs, sorted(set(conflicts))


def find_named_file(root, filename):
    """Find an exact filename below root, preferring the shallowest path."""
    if os.path.isfile(root) and os.path.basename(root) == filename:
        return root
    matches = []
    if os.path.isdir(root):
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in {".git", "node_modules", "__pycache__"})
            if filename in files:
                matches.append(os.path.join(current, filename))
    if not matches:
        return None
    matches.sort(key=lambda p: (p.count(os.sep), len(p), p))
    return matches[0]


def strip_accidental_source_prefix(paragraph_id, source_id):
    """Accept source:id only as a fallback; canonical output uses the raw JATS id."""
    prefix = source_id + ":"
    if paragraph_id.startswith(prefix):
        return paragraph_id[len(prefix):]
    return paragraph_id
