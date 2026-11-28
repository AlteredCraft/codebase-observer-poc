"""LLM producer: a short name and summary for each module and package.

Labels are cached by content hash. A package's hash covers its children, so a
change relabels the module it touched and the packages above it, nothing else.
"""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import anthropic

MODEL = "claude-opus-5-5"

SYSTEM = """You write labels for an architecture map of a Python codebase. \
Developers use the map to find their way around code they did not write.

For the module or package you are given, return:
- title: two to four words naming its responsibility, in plain language. \
Do not repeat the file or package name.
- summary: one or two sentences saying what it does and what role it plays \
for the code around it. State facts visible in the material; do not speculate."""

LABEL_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "summary": {"type": "string"}},
    "required": ["title", "summary"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Label:
    title: str
    summary: str


@dataclass(frozen=True)
class LabelRun:
    labelled: int
    cached: int
    skipped: int


class Labeler(Protocol):
    model: str

    def label(self, kind: str, node_id: str, context: str) -> Label: ...


class LabelRefused(RuntimeError):
    pass


class ClaudeLabeler:
    model = MODEL

    def __init__(self, client: anthropic.Anthropic | None = None) -> None:
        self._client = client or anthropic.Anthropic()

    def label(self, kind: str, node_id: str, context: str) -> Label:
        response = self._client.beta.messages.create(
            model=self.model,
            max_tokens=2000,
            system=SYSTEM,
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": LABEL_SCHEMA},
            },
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": f"{kind}: {node_id}\n\n{context}"}],
        )
        if response.stop_reason == "refusal":
            raise LabelRefused(f"the model declined to label {node_id}")
        text = next(block.text for block in response.content if block.type == "text")
        return Label(**json.loads(text))


def _context(conn: sqlite3.Connection, node: sqlite3.Row, children: list[sqlite3.Row]) -> str:
    source = Path(node["path"]).read_text().strip() if node["path"] else ""
    if not children:
        return source
    labels = {
        row["node_id"]: row
        for row in conn.execute("SELECT * FROM labels")
    }
    parts = []
    for child in children:
        label = labels.get(child["id"])
        described = f"{label['title']}: {label['summary']}" if label else "(empty)"
        parts.append(f"- {child['kind']} {child['id']} — {described}")
    listing = "Contents:\n" + "\n".join(parts)
    return f"{listing}\n\n__init__.py:\n{source}" if source else listing


def run_label_pass(conn: sqlite3.Connection, labeler: Labeler) -> LabelRun:
    groups = conn.execute(
        "SELECT * FROM nodes WHERE kind IN ('package', 'module')"
        " ORDER BY LENGTH(id) - LENGTH(REPLACE(id, '.', '')) DESC, id"
    ).fetchall()
    labelled = cached = skipped = 0
    for node in groups:
        existing = conn.execute(
            "SELECT content_hash FROM labels WHERE node_id = ?", (node["id"],)
        ).fetchone()
        if existing and existing["content_hash"] == node["content_hash"]:
            cached += 1
            continue
        children = conn.execute(
            "SELECT * FROM nodes WHERE parent = ? AND kind IN ('package', 'module') ORDER BY id",
            (node["id"],),
        ).fetchall()
        context = _context(conn, node, children)
        if not context:
            skipped += 1
            continue
        label = labeler.label(node["kind"], node["id"], context)
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO labels VALUES (?, ?, ?, ?, ?)",
                (node["id"], node["content_hash"], label.title, label.summary, labeler.model),
            )
        labelled += 1
    return LabelRun(labelled=labelled, cached=cached, skipped=skipped)
