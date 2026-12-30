"""Reads token usage from Gemini CLI chat logs (~/.gemini/tmp/*/chats/)."""

import json
from datetime import datetime, timezone
from pathlib import Path


def _parse_ts(raw):
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _entries(path: Path):
    """Yield the JSON objects of a chat: older versions write one document
    with a `messages` list, newer ones a line per message."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        if path.suffix == ".json":
            try:
                doc = json.load(f)
            except json.JSONDecodeError:
                return
            if isinstance(doc, dict):
                yield doc
                messages = doc.get("messages")
                yield from (m for m in messages if isinstance(m, dict)) if isinstance(messages, list) else ()
            return
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                yield entry


def _tokens(raw: dict) -> dict:
    def count(key):
        value = raw.get(key)
        return max(int(value), 0) if isinstance(value, (int, float)) else 0

    prompt, output, cached = count("input"), count("output"), count("cached")
    thoughts, tool = count("thoughts"), count("tool")
    # `input` normally includes the cached tokens. Only a total that adds up
    # with `cached` counted on top says otherwise.
    if not cached or count("total") != prompt + output + cached + thoughts + tool:
        prompt = max(prompt - cached, 0)
    return {
        "input_tokens": prompt + tool,
        "output_tokens": output + thoughts,  # thinking is billed as output
        "cache_creation_tokens": 0,
        "cache_read_tokens": cached,
    }


def _project(path: Path):
    folder = next((p.parent for p in path.parents if p.name == "chats"), path.parent)
    try:
        return (folder / ".project_root").read_text(encoding="utf-8").strip() or folder.name
    except (OSError, UnicodeDecodeError):
        return folder.name


def iter_records(root: Path):
    paths = {
        p
        for pattern in ("chats/**/*.json*", "*/chats/**/*.json*", "tmp/*/chats/**/*.json*")
        for p in root.glob(pattern)
        if p.suffix in (".json", ".jsonl")
    }
    # A message is written again each time it is updated: the last one wins.
    records = {}
    for path in sorted(paths):
        session, model, project = path.stem, None, _project(path)
        try:
            for entry in _entries(path):
                session = entry.get("sessionId") or session
                model = entry.get("model") or model
                raw = entry.get("tokens")
                ts = _parse_ts(entry.get("timestamp"))
                if entry.get("type") != "gemini" or not isinstance(raw, dict) or ts is None:
                    continue
                tokens = _tokens(raw)
                if not any(tokens.values()):
                    continue
                records[(session, entry.get("id") or (ts, *tokens.values()))] = {
                    "timestamp": ts,
                    "model": model or "unknown",
                    "session_id": session,
                    "project": project,
                    "source": "gemini-cli",
                    **tokens,
                }
        except OSError:
            continue
    yield from records.values()
