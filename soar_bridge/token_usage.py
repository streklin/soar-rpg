"""
Token usage tracking for the narration LLMs.

Each LLM wrapper owns a TokenUsageTracker and calls record() with the messages an
agent.invoke() returned. The tracker reads LangChain's standard `usage_metadata` from every
AI message, so it works the same for ChatOllama (qwen3:4b) and ChatAnthropic (Claude).
Note: with Ollama, output_tokens includes Qwen3's thinking tokens.
"""
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable, Optional


@dataclass
class LLMCall:
    label: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    reasoning_tokens: Optional[int]
    cache_read_tokens: int      # part of input_tokens read from the prompt cache (0.1x price)
    cache_write_tokens: int     # part of input_tokens written to the prompt cache (1.25x price)
    seconds: float


@dataclass
class TokenUsageTracker:
    name: str
    model: str
    calls: list[LLMCall] = field(default_factory=list)

    @staticmethod
    def _usage(messages: Iterable[Any]) -> tuple[int, int, int, Optional[int], int, int]:
        """
        Sums usage_metadata over the AI messages of one invoke() result. For Claude,
        langchain-anthropic's input_tokens already includes cache reads and writes.
        """
        inp = out = tot = cache_read = cache_write = 0
        reasoning: Optional[int] = None
        for m in messages:
            usage = getattr(m, "usage_metadata", None)
            if not usage:
                continue
            inp += int(usage.get("input_tokens", 0) or 0)
            out += int(usage.get("output_tokens", 0) or 0)
            tot += int(usage.get("total_tokens", 0) or 0)
            details = usage.get("input_token_details") or {}
            cache_read += int(details.get("cache_read", 0) or 0)
            cache_write += int(details.get("cache_creation", 0) or 0)
            r = (usage.get("output_token_details") or {}).get("reasoning")
            if r is not None:
                reasoning = (reasoning or 0) + int(r)
        return inp, out, tot or inp + out, reasoning, cache_read, cache_write

    def record(self, label: str, messages: Iterable[Any], started: float) -> LLMCall:
        """Records one invoke(); `started` is the time.perf_counter() taken before it."""
        inp, out, tot, reasoning, cache_read, cache_write = self._usage(messages)
        call = LLMCall(label, inp, out, tot, reasoning, cache_read, cache_write,
                       round(time.perf_counter() - started, 3))
        self.calls.append(call)
        return call

    def totals(self) -> dict:
        reasoning = [c.reasoning_tokens for c in self.calls if c.reasoning_tokens is not None]
        return {
            "calls": len(self.calls),
            "input_tokens": sum(c.input_tokens for c in self.calls),
            "output_tokens": sum(c.output_tokens for c in self.calls),
            "total_tokens": sum(c.total_tokens for c in self.calls),
            "reasoning_tokens": sum(reasoning) if reasoning else None,
            "cache_read_tokens": sum(c.cache_read_tokens for c in self.calls),
            "cache_write_tokens": sum(c.cache_write_tokens for c in self.calls),
            "seconds": round(sum(c.seconds for c in self.calls), 3),
        }

    def report(self) -> dict:
        return {
            "name": self.name,
            "model": self.model,
            "totals": self.totals(),
            "calls": [asdict(c) for c in self.calls],
        }
