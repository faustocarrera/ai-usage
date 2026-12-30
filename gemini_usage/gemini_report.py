import json
from collections import defaultdict
from datetime import datetime

from session_report import SessionReport


class GeminiSessionReport(SessionReport):
    """Per-session report. Reuses SessionReport's date filtering, active time
    and tables, but has no prompt, tool or edit columns: only model requests
    are read from the Gemini logs."""

    TOKENS = ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens")

    def collect(self):
        sessions = {}
        for r in self.usage.iter_usage_records():
            s = sessions.setdefault(r["session_id"], self._new_session(r["session_id"]))
            s["project"] = s["project"] or r["project"]
            s["source"] = r["source"]
            s["times"].append(r["timestamp"])
            s["models"].add(r["model"])
            for k in self.TOKENS:
                s[k] += r[k]
            s["cost"] += self.usage.record_cost(r)
        self._raw = sessions
        return sessions

    def build(self, since=None, until=None):
        sessions = super().build(since, until)
        for s in sessions:
            s["source"] = self._raw[s["id"]]["source"]
            s["requests"] = len(self._raw[s["id"]]["times"])
        return sessions

    def summary(self, sessions):
        first, last = sessions[0]["start"].date(), sessions[-1]["start"].date()
        span = f"on {first}" if first == last else f"between {first} and {last}"
        return (
            f"{self._plural(len(sessions), 'session')} in "
            f"{self._plural(len({s['project'] for s in sessions}), 'project')} {span}: "
            f"{sum(s['active_min'] for s in sessions)} active min, "
            f"{self._plural(sum(s['requests'] for s in sessions), 'request')}, "
            f"${sum(s['cost'] for s in sessions):.2f} of usage."
        )

    def render(self, sessions, markdown=False):
        if not sessions:
            return "No sessions found."

        def section(title, body):
            return f"## {title}\n\n{body}" if markdown else f"{title}\n{'=' * len(title)}\n{body}"

        def totals(key):
            groups = defaultdict(lambda: [0, 0, 0, 0.0])
            for s in sessions:
                g = groups[key(s)]
                g[0] += 1
                g[1] += s["active_min"]
                g[2] += s["requests"]
                g[3] += s["cost"]
            return groups

        def total_rows(items):
            return [[k, n, minutes, requests, f"${cost:.2f}"] for k, (n, minutes, requests, cost) in items]

        columns = ["Sessions", "Active min", "Requests", "Cost"]
        projects = totals(lambda s: s["project"]).items()
        days = totals(lambda s: s["start"].date().isoformat()).items()
        parts = [
            section("Summary", self.summary(sessions)),
            section("Sessions", self._table(
                ["Session", "Source", "Project", "Date", "Time", "Active min", "Models",
                 "Requests", "Input", "Output", "Cache Read", "Cost"],
                [[s["id"][:8], s["source"], s["project"], s["start"].date().isoformat(),
                  f"{s['start']:%H:%M}-{s['end']:%H:%M}", s["active_min"], ", ".join(s["models"]),
                  s["requests"], f"{s['input_tokens']:,}", f"{s['output_tokens']:,}",
                  f"{s['cache_read_tokens']:,}", f"${s['cost']:.2f}"]
                 for s in sessions],
                markdown,
            )),
            section("By project", self._table(
                ["Project", *columns], total_rows(sorted(projects, key=lambda kv: -kv[1][3])), markdown)),
            section("By day", self._table(["Date", *columns], total_rows(sorted(days)), markdown)),
        ]
        if markdown:
            parts.insert(0, f"# Gemini report {datetime.now():%Y-%m-%d}")
        return "\n\n".join(parts)

    @classmethod
    def to_json(cls, sessions) -> str:
        return json.dumps([
            {
                "id": s["id"],
                "source": s["source"],
                "project": s["project"],
                "start": s["start"].isoformat(),
                "end": s["end"].isoformat(),
                "active_min": s["active_min"],
                "models": s["models"],
                "requests": s["requests"],
                **{k: s[k] for k in cls.TOKENS},
                "cost_usd": round(s["cost"], 4),
                "energy_wh": round(s["energy_wh"], 2),
                "water_l": round(s["water_l"], 4),
            }
            for s in sessions
        ], indent=2)
