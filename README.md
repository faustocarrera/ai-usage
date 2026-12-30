# ai-usage

Token usage and cost reports for Claude Code, Antigravity, and Gemini CLI on \*nix systems.

Reads local session logs, aggregates token usage by day, week, month, or session, and prices it using [LiteLLM's model price table](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json).

Pure Python 3 standard library — no dependencies, no install step.

| CLI            | Target                                           | Default log location                                                                 |
| -------------- | ------------------------------------------------ | ------------------------------------------------------------------------------------ |
| `claude_usage` | Claude Code                                      | `~/.claude/projects/` (`.jsonl` transcripts)                                         |
| `gemini_usage` | Antigravity (incl. T3 Code & Orca) & Gemini CLI  | `~/.gemini/antigravity*/conversations/*.db` and `~/.gemini/tmp/*/chats/`             |

## Usage

Both CLIs share the same subcommands and flags:

```bash
python3 claude_usage daily     # or: python3 gemini_usage daily
python3 claude_usage weekly
python3 claude_usage monthly
```

```bash
Date | Input | Output | Cache Create | Cache Read | Cost (USD) | Energy (Wh) | Water (L) | Models
-----------+-------+--------+--------------+------------+------------+-------------+-----------+------------------------------
2026-07-22 | 4,590 | 12,790 | 34,849 | 329,789 | $0.73 | 1.2 | 0.002 | <synthetic>, claude-opus-4-8
2026-07-23 | 4 | 671 | 9,403 | 33,602 | $0.09 | 0.0 | 0.000 | claude-opus-4-8
-----------+-------+--------+--------------+------------+------------+-------------+-----------+------------------------------
TOTAL | 4,594 | 13,461 | 44,252 | 363,391 | $0.82 | 1.3 | 0.003 |
```

### Options

All subcommands accept the same flags:

| Flag                | Description                                                    |
| ------------------- | -------------------------------------------------------------- |
| `--since YYYYMMDD`  | Only include usage on or after this date                       |
| `--until YYYYMMDD`  | Only include usage on or before this date                      |
| `--json`            | Emit JSON instead of a table                                   |
| `--path PATH`       | Override the logs directory (default `~/.claude/projects` for `claude_usage`, `~/.gemini` for `gemini_usage`) |
| `--refresh-pricing` | Force a re-download of the pricing table                       |

### Session report

`report` breaks usage down per session instead of per period, using only the local logs (no hooks or extra setup needed):

```bash
python3 claude_usage report
python3 gemini_usage report --since 20261201
python3 claude_usage report --since 20261001 --markdown > report.md
python3 claude_usage report --json
```

For `claude_usage`, it prints:

| Section            | What's in it                                                                         |
| ------------------ | ------------------------------------------------------------------------------------ |
| Summary            | Sessions, projects, active minutes, prompts, tool calls, cost, edits and lines changed |
| Sessions           | One row per session: project, start/end time, active minutes, models, prompts, tool calls, edits, files, lines, cost |
| By project         | Totals per working directory                                                         |
| By day             | Totals per day the session started                                                   |
| Tool usage         | Calls per tool (`Bash`, `Edit`, `Read`, MCP tools, …)                                |
| Most edited files  | Top 20 files by successful `Edit`/`MultiEdit`/`Write`/`NotebookEdit` calls           |

```bash
Session  | Project              | Date       | Time        | Active min | Models          | Prompts | Tools | Edits | Files | Lines   | Cost
---------+----------------------+------------+-------------+------------+-----------------+---------+-------+-------+-------+---------+------
b2dc23a2 | ~/code/claude-usage  | 2026-10-23 | 22:59-23:00 | 2          | claude-opus-5-5 | 1       | 8     | 1     | 1     | +356/-0 | $0.60
```

`--since`/`--until` keep or drop a session whole, based on the day it started. `--markdown` only applies to `report`. `gemini_usage report` lists requests, tokens, active time, and cost per session (no prompt, tool, or edit columns).

### Examples

```bash
# Cost for a single month
python3 claude_usage daily --since 20260701 --until 20260731

# Machine-readable monthly totals
python3 claude_usage monthly --json
python3 gemini_usage monthly --json
```

```json
{
  "2026-06": {
    "input_tokens": 75864,
    "output_tokens": 465762,
    "cache_creation_tokens": 1986898,
    "cache_read_tokens": 19137683,
    "cost_usd": 32.0111,
    "energy_wh": 37.64,
    "water_l": 0.0753,
    "models": [
      "claude-fable-5",
      "claude-haiku-4-5-20251001",
      "claude-opus-4-8",
      "claude-sonnet-4-6"
    ]
  }
}
```

## Gemini usage notes

`gemini_usage` reads from both Antigravity and Gemini CLI:

| Source      | Where it is read from                                                                     |
| ----------- | ----------------------------------------------------------------------------------------- |
| Antigravity | `~/.gemini/antigravity*/conversations/*.db`, plus the copies run by T3 Code and Orca       |
| Gemini CLI  | `~/.gemini/tmp/*/chats/` (`.json` and `.jsonl`)                                           |

- `--path` replaces `~/.gemini`; T3 Code and Orca are then not scanned.
- Antigravity can also run Claude and GPT-OSS models. They are included, since the usage is Antigravity's.
- Effort levels and rollout tags are folded into the base model: `gemini-3.8-flash-n` and `Gemini 3.8 Flash (High)` both count as `gemini-3.8-flash`.
- Thinking tokens count as output, which is how they are billed. Requests with over 200k prompt tokens use the long-context rate where the model has one.
- A model with no known price counts as `$0.00`, with a warning on stderr.
- Antigravity's database format is undocumented and may change. The field layout follows [ccusage](https://github.com/ccusage/ccusage)'s adapter (MIT).

## Export as a zipapp (for easier usage on other machines)

```bash
python3 -m zipapp claude_usage -p "/usr/bin/env python3" -o bin/claude_usage
python3 -m zipapp gemini_usage -p "/usr/bin/env python3" -o bin/gemini_usage
chmod +x bin/claude_usage bin/gemini_usage

# Usage on another machine:
bin/claude_usage daily --since 20260601 --until 20260630
bin/gemini_usage daily --since 20261201 --until 20261231
```

## Notes

- **Costs are estimates.** They are computed from published per-token rates, so the numbers reflect what the usage would cost on the API. If you're on a subscription plan, this is not what you are billed.
- Claude Code sometimes records the same message in more than one transcript file. Messages are deduplicated by message and request ID so totals aren't inflated.
- The pricing table is cached in `.cache/model_prices.json` and refreshed at most once every 24 hours. If the download fails, the stale cache is used; with no cache at all, costs display as `$0.00` and a warning is printed to stderr.
- Models missing from the pricing table — such as the `<synthetic>` pseudo-model Claude Code writes for locally generated messages — are counted as free but still listed in the `Models` column.
- In `report`, **active minutes** add up the gaps between transcript entries, skipping any gap over 15 minutes, so a session left open overnight doesn't count as hours of work. Lines changed come from the diffs Claude Code stores with each successful edit; failed edits are not counted.
- **Energy (Wh) and Water (L) are rough estimates**, not measurements. They're derived from a published per-token rate for a "median Claude Code session" (~500k input + ~90k output tokens ≈ 41 Wh / 0.082 L) applied uniformly to each period's input + output tokens. Cache tokens aren't factored in, since the source data doesn't break those out.

## License

MIT — see [LICENSE](LICENSE).
