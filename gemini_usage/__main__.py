#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gemini-usage: analyze Gemini token usage/cost from local logs.

Reads Antigravity conversations (~/.gemini/antigravity*/conversations/*.db) and
Gemini CLI chats (~/.gemini/tmp/*/chats/), aggregates token usage by
day/week/month, and prices it using a locally-cached copy of LiteLLM's model
price table.
"""

import sys

from gemini_report import GeminiSessionReport
from gemini_usage import GeminiUsage
from utils import build_parser


def main():
    parser = build_parser(
        description=__doc__,
        default_path=GeminiUsage.DEFAULT_GEMINI_DIR,
        prog="gemini_usage",
        path_help="Gemini data directory (default: ~/.gemini)",
    )
    args = parser.parse_args()

    usage = GeminiUsage(gemini_dir=args.path)
    usage.load_pricing(force_refresh=args.refresh_pricing)

    if args.command == "report":
        report = GeminiSessionReport(usage)
        sessions = report.build(since=args.since, until=args.until)
        print(report.to_json(sessions) if args.json else report.render(sessions, markdown=args.markdown))
    else:
        groups = usage.aggregate(args.command, since=args.since, until=args.until)
        if args.json:
            print(usage.groups_to_json(groups))
        else:
            label = {"daily": "Date", "weekly": "Week", "monthly": "Month"}[args.command]
            usage.print_table(groups, label)

    if usage.unpriced and usage.pricing_cache.pricing:
        print(
            f"[warn] no price found, counted as $0: {', '.join(sorted(usage.unpriced))}",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
