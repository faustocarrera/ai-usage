"""Reads token usage from Antigravity's local conversation databases.

Each conversation is a SQLite file whose `gen_metadata` and `steps` tables hold
undocumented protobuf blobs. The field numbers and model ids below follow
ccusage's Antigravity adapter (https://github.com/ccusage/ccusage, MIT).
"""

import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

# Numeric model ids, for the rows that don't log a model name.
MODEL_IDS = {
    246: "gemini-2.5-pro",
    312: "gemini-2.5-flash",
    313: "gemini-2.5-flash",
    329: "gemini-2.5-flash",
    330: "gemini-2.5-flash-lite",
    342: "gpt-oss-120b",
    1016: "gemini-3.1-pro",
    1018: "gemini-3-flash-preview",
    1020: "gemini-3.5-flash",
    1026: "claude-opus-4-6",
    1035: "claude-sonnet-4-6",
    1036: "gemini-3.1-pro",
    1037: "gemini-3.1-pro",
    1047: "gemini-3-flash-preview",
    1050: "gemini-3.1-flash-lite",
    1071: "gemini-3.6-flash",
    1072: "gemini-3.6-flash",
    1073: "gemini-3.6-flash",
    1084: "gemini-3-flash-preview",
    1132: "gemini-3.5-flash",
    1133: "gemini-3.5-flash",
    1187: "gemini-3.5-flash",
    1298: "gemini-3.7-flash",
    1299: "gemini-3.7-flash",
    1300: "gemini-3.7-flash",
    1318: "gemini-3.8-flash",
    1319: "gemini-3.8-flash",
    1320: "gemini-3.8-flash",
    1401: "claude-opus-5-5",
    1402: "claude-opus-5-5",
    1404: "claude-sonnet-5-5",
    1417: "gemini-4-argon",
    1418: "gemini-4-argon",
    1419: "gemini-4-argon",
    1427: "gemini-4-carbon",
    1437: "gemini-4-carbon",
    1525: "gemini-4-hydrogen",
    1526: "gemini-4-hydrogen",
    1530: "gemini-4-hydrogen",
    1533: "gemini-4-neon",
}

# Internal names that say nothing about the model they bill as.
MODEL_ALIASES = {
    "gemini-pro-default": "gemini-3.1-pro",
    "gemini-pro-agent": "gemini-3.1-pro",
    "gemini-3-flash": "gemini-3-flash-preview",
    "gemini-3-flash-c": "gemini-3-flash-preview",
    "gemini-3-flash-a": "gemini-3.5-flash",
    "gemini-3-flash-b": "gemini-3.5-flash",
    "gemini-3-flash-agent": "gemini-3.5-flash",
    "gemini-3-flash-agent-a": "gemini-3.5-flash",
    "gemini-3-flash-agent-b": "gemini-3.5-flash",
    "gemini-hydrogen": "gemini-4-hydrogen",
    "gemini-flash-worker-agy": "gemini-4-hydrogen",
    "gemini-neon": "gemini-4-neon",
    "gemini-pro-orchestrator-neon": "gemini-4-neon",
}

# Effort levels and rollout tags; they don't change the price. Anything not
# listed (e.g. "-lite") is a different model and must stay.
VARIANT_SUFFIX = re.compile(
    r"(-(extra|xhigh|high|medium|low|thinking|tiered|control|trial|[a-z]))+$"
)

TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_tokens",
    "cache_read_tokens",
)


def canonical_model(raw: str) -> str:
    """'Gemini 3.8 Flash (High)' and 'gemini-3.8-flash-n' -> 'gemini-3.8-flash'."""
    name = raw.strip().lower().split("(")[0].strip().replace(" ", "-")
    if name.startswith("claude-"):
        name = name.replace(".", "-")
    if name in MODEL_ALIASES:
        return MODEL_ALIASES[name]
    name = VARIANT_SUFFIX.sub("", name)
    return MODEL_ALIASES.get(name, name)


# ---------------------------------------------------------------------------
# Protobuf wire format
# ---------------------------------------------------------------------------


def _varint(blob, i):
    value = shift = 0
    while True:
        byte = blob[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, i
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def decode(blob) -> dict:
    """{field number: [values]}; varints as int, length-delimited as bytes.
    Raises ValueError/IndexError on anything that isn't valid protobuf."""
    fields = {}
    i = 0
    while i < len(blob):
        tag, i = _varint(blob, i)
        wire = tag & 7
        if wire == 0:
            value, i = _varint(blob, i)
        elif wire in (1, 2, 5):
            if wire == 2:
                size, i = _varint(blob, i)
            else:
                size = 8 if wire == 1 else 4
            value = blob[i:i + size]
            i += size
            if i > len(blob):
                raise ValueError("truncated field")
            if wire != 2:
                continue  # fixed-width fields are never needed
        else:
            raise ValueError(f"unsupported wire type {wire}")
        fields.setdefault(tag >> 3, []).append(value)
    return fields


def _int(fields, number):
    return next((v for v in reversed(fields.get(number, [])) if isinstance(v, int)), 0)


def _bytes(fields, number):
    return next((v for v in fields.get(number, []) if isinstance(v, bytes)), b"")


def _text(fields, number):
    return _bytes(fields, number).decode("utf-8", errors="replace").strip()


def _timestamp(blob):
    fields = decode(blob)
    seconds = _int(fields, 1)
    if not 0 < seconds < 253402300800:  # year 10000
        return None
    return datetime.fromtimestamp(seconds, timezone.utc)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


def _usage(blob):
    f = decode(blob)
    reasoning, visible = _int(f, 9), _int(f, 10)
    return {
        "model_id": _int(f, 1),
        "input_tokens": _int(f, 2),
        # Field 3 is the total; thinking tokens are billed as output.
        "output_tokens": max(_int(f, 3), visible + reasoning),
        "cache_creation_tokens": _int(f, 4),
        "cache_read_tokens": _int(f, 5),
        "ids": {
            f"{kind}:{_text(f, n)}"
            for kind, n in (("response", 11), ("provider", 12), ("message", 7))
            if _text(f, n)
        },
    }


def _usages(primary, retries):
    """The main attempt first, then retries. The retry list also repeats the
    main attempt; when that copy has no id of its own, dedup can't catch it."""
    main = [_usage(primary)] if primary else []
    others = []
    for blob in retries:
        inner = _bytes(decode(blob), 2)
        if inner:
            others.append(_usage(inner))
    if main:
        for u in others:
            if u["ids"] <= main[0]["ids"] and all(
                u[k] == main[0][k] for k in ("model_id", *TOKEN_FIELDS)
            ):
                others.remove(u)
                break
    return main, others


def _generation(blob, session, idx):
    root = decode(blob)
    chat = decode(_bytes(root, 1))
    steps = []
    for value in root.get(2, []):
        if isinstance(value, int):
            steps.append(value)
            continue
        i = 0
        while i < len(value):
            step, i = _varint(value, i)
            steps.append(step)
    main, retries = _usages(_bytes(chat, 4), chat.get(17, []))
    return {
        "name": _text(chat, 19) or _text(chat, 21),
        "model_id": _int(chat, 3),
        "timestamp": _timestamp(_bytes(decode(_bytes(chat, 9)), 4)),
        "row_ids": {f"step:{session}:{s}" for s in steps} or {f"gen:{session}:{idx}"},
        "main": main,
        "retries": retries,
    }


def _step(blob, session, idx):
    f = decode(blob)
    info = decode(_bytes(f, 24))
    main, retries = _usages(_bytes(f, 9), f.get(28, []))
    return {
        "name": _text(info, 12) or _text(info, 8),
        "model_id": _int(info, 1),
        "timestamp": _timestamp(_bytes(f, 8) or _bytes(f, 1)),
        "row_ids": {f"step:{session}:{idx}"},
        "main": main,
        "retries": retries,
    }


def _model(row, usage, inherited):
    """(model, rank): a logged name beats a known id, which beats a guess."""
    usage_id = usage["model_id"] or row["model_id"]
    if row["name"] and usage_id == (row["model_id"] or usage_id):
        return canonical_model(row["name"]), 3
    if usage_id in MODEL_IDS:
        return MODEL_IDS[usage_id], 2
    if row["name"] or inherited:
        return canonical_model(row["name"] or inherited), 1
    return (f"antigravity-model-{usage_id}" if usage_id else "unknown"), 0


def _connect(path: Path):
    # The databases use WAL mode, which a plain read-only open can't handle
    # once Antigravity has removed the -wal/-shm files. With no WAL to replay,
    # "immutable" is accurate and leaves nothing behind in the user's folder.
    wal = path.with_name(path.name + "-wal")
    live = wal.exists() and wal.stat().st_size > 0
    return sqlite3.connect(
        f"{path.resolve().as_uri()}?mode=ro{'' if live else '&immutable=1'}", uri=True
    )


def read_database(path: Path):
    """Usage records of one conversation, before cross-file dedup."""
    session = path.stem
    bad_rows = 0
    generations, steps = [], []
    project = started = None

    conn = _connect(path)
    try:
        tables = {n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "gen_metadata" not in tables:
            return []
        if "trajectory_metadata_blob" in tables:
            for (blob,) in conn.execute("SELECT data FROM trajectory_metadata_blob"):
                try:
                    f = decode(blob or b"")
                    started = started or _timestamp(_bytes(f, 2))
                    uri = _text(decode(_bytes(f, 1)), 1)
                except (ValueError, IndexError):
                    continue
                if uri.startswith("file://"):
                    project = project or unquote(urlparse(uri).path)
        sources = [(generations, _generation, "SELECT idx, data FROM gen_metadata ORDER BY idx")]
        if "steps" in tables:
            sources.append((steps, _step,
                            "SELECT idx, metadata FROM steps WHERE metadata IS NOT NULL ORDER BY idx"))
        for rows, parse, query in sources:
            for idx, blob in conn.execute(query):
                try:
                    rows.append(parse(blob or b"", session, idx))
                except (ValueError, IndexError):
                    bad_rows += 1
    finally:
        conn.close()

    if bad_rows:
        print(f"[warn] {path}: skipped {bad_rows} unreadable rows", file=sys.stderr)

    # Many generations carry no time of their own; borrow it from the step
    # they are linked to.
    times = {}
    for row in steps + generations:
        if row["timestamp"]:
            ids = set(row["row_ids"]).union(*(u["ids"] for u in row["main"] + row["retries"]))
            for i in ids:
                times[i] = min(times.get(i, row["timestamp"]), row["timestamp"])

    records = []
    for rows in (generations, steps):
        inherited = None if rows is generations else next(
            (g["name"] for g in reversed(generations) if g["name"]), None)
        for row in rows:
            inherited = row["name"] or inherited
            for usage in row["main"] + row["retries"]:
                if not any(usage[k] for k in TOKEN_FIELDS):
                    continue
                known = [times[i] for i in usage["ids"] | row["row_ids"] if i in times]
                timestamp = row["timestamp"] or min(known, default=None) or started
                if timestamp is None:
                    continue
                ids = set(usage["ids"])
                # Only the main attempt may be matched by row: a retry shares
                # the row but is separate usage.
                if not ids and any(usage is u for u in row["main"]):
                    ids = set(row["row_ids"])
                model, rank = _model(row, usage, inherited)
                records.append({
                    "timestamp": timestamp,
                    "time_rank": 2 if row["timestamp"] else 1 if known else 0,
                    "model": model,
                    "model_rank": rank,
                    "session_id": session,
                    "project": project,
                    "source": "antigravity",
                    "ids": ids,
                    **{k: usage[k] for k in TOKEN_FIELDS},
                })
    return records


def _merge(target, other):
    for k in TOKEN_FIELDS:
        target[k] = max(target[k], other[k])
    if other["model_rank"] > target["model_rank"]:
        target["model"], target["model_rank"] = other["model"], other["model_rank"]
    if (-other["time_rank"], other["timestamp"]) < (-target["time_rank"], target["timestamp"]):
        target["timestamp"], target["time_rank"] = other["timestamp"], other["time_rank"]
    target["project"] = target["project"] or other["project"]
    target["ids"] |= other["ids"]


def dedupe(records):
    """Merge records sharing any id. The same request shows up in both tables,
    and whole conversations are copied between the Antigravity folders."""
    slots, index = [], {}
    for record in records:
        matches = sorted({index[i] for i in record["ids"] if i in index})
        if not matches:
            position = len(slots)
            slots.append(record)
        else:
            position = matches[0]
            for duplicate in matches[1:]:
                _merge(slots[position], slots[duplicate])
                slots[duplicate] = None
            _merge(slots[position], record)
        for i in slots[position]["ids"]:
            index[i] = position
    return [r for r in slots if r]


def iter_records(roots):
    # All roots go through one dedupe(), as they can hold the same conversation.
    paths = {
        path
        for root in roots
        for pattern in ("conversations/*.db", "*/conversations/*.db")
        for path in root.glob(pattern)
    }
    records = []
    for path in sorted(paths):
        try:
            records += read_database(path)
        except (sqlite3.Error, OSError) as e:
            print(f"[warn] skipping {path}: {e}", file=sys.stderr)
    yield from dedupe(records)
