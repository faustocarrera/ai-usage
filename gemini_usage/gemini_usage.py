from pathlib import Path

import antigravity
import gemini_cli
from claude_usage import ClaudeUsage


class GeminiUsage(ClaudeUsage):
    """ClaudeUsage's aggregation and rendering over Gemini CLI and Antigravity
    logs. Only where records come from and how they are priced differs."""

    DEFAULT_GEMINI_DIR = Path("~/.gemini").expanduser()
    # Other apps that run Antigravity keep its conversations in their own
    # folders, relative to the home directory. Scanned only by default, never on top of an explicit --path.
    EMBEDDED_ANTIGRAVITY = (
        ".t3/userdata/providers/antigravity/*",
        ".t3/dev/providers/antigravity/*",
        "Library/Application Support/orca/agy-sessions",
        ".config/orca/agy-sessions",
    )
    LONG_CONTEXT_TOKENS = 200_000
    # Models LiteLLM lists only under a name that can't be derived.
    PRICE_ALIASES = {"gpt-oss-120b": "vertex_ai/openai/gpt-oss-120b-maas"}

    def __init__(self, gemini_dir=None):
        super().__init__()
        self.gemini_dir = Path(gemini_dir or self.DEFAULT_GEMINI_DIR).expanduser()
        self.unpriced = set()

    def iter_usage_records(self):
        yield from antigravity.iter_records(self._antigravity_roots())
        yield from gemini_cli.iter_records(self.gemini_dir)

    def _antigravity_roots(self):
        roots = [self.gemini_dir]
        if self.gemini_dir == self.DEFAULT_GEMINI_DIR:
            home = Path.home()
            for pattern in self.EMBEDDED_ANTIGRAVITY:
                roots += home.glob(pattern)
        return roots

    def _price(self, model: str):
        """Exact names only. PricingCache's loose suffix match could silently
        price a new Gemini model as an unrelated one."""
        prices = self.pricing_cache.pricing
        name = self.PRICE_ALIASES.get(model, model)
        for candidate in (name, f"gemini/{name}", f"{name}-preview", f"gemini/{name}-preview"):
            if candidate in prices:
                return prices[candidate]
        return None

    def record_cost(self, r: dict) -> float:
        p = self._price(r["model"])
        if p is None:
            self.unpriced.add(r["model"])
            return 0.0
        prompt = r["input_tokens"] + r["cache_creation_tokens"] + r["cache_read_tokens"]

        def rate(field):
            if prompt > self.LONG_CONTEXT_TOKENS:
                return p.get(f"{field}_above_200k_tokens", p[field])
            return p[field]

        return (
            r["input_tokens"] * rate("input_cost_per_token")
            + r["output_tokens"] * rate("output_cost_per_token")
            + r["cache_creation_tokens"] * p["cache_creation_input_token_cost"]
            + r["cache_read_tokens"] * rate("cache_read_input_token_cost")
        )
