"""Request-local evaluation-only model usage; no prompts or personal data."""
from contextvars import ContextVar
from dataclasses import dataclass

active_usage = ContextVar("active_usage", default=None)


class EvaluationBudgetExceeded(RuntimeError):
    pass


@dataclass
class Usage:
    input_rate: float | None = None       # INR per million tokens
    output_rate: float | None = None
    cached_rate: float | None = None
    max_cost: float | None = None
    max_calls: int = 400
    calls: int = 0
    responses: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    missing_usage: int = 0
    failed_calls: int = 0
    stopped: bool = False

    @property
    def cost(self):
        if self.input_rate is None or self.output_rate is None:
            return None
        cached_rate = self.input_rate if self.cached_rate is None else self.cached_rate
        return ((self.input_tokens - self.cached_tokens) * self.input_rate
                + self.cached_tokens * cached_rate
                + self.output_tokens * self.output_rate) / 1_000_000

    def before_call(self, system_text, user_text, max_output):
        # Conservative byte-based bound plus message overhead; not a provider billing guarantee.
        max_input = len(system_text.encode('utf-8')) + len(user_text.encode('utf-8')) + 2048
        projected = 0 if self.cost is None else self.cost + (max_input * self.input_rate + max_output * self.output_rate) / 1_000_000
        if self.calls >= self.max_calls or (self.max_cost is not None and projected > self.max_cost):
            self.stopped = True
            raise EvaluationBudgetExceeded('Evaluation budget reached')
        self.calls += 1

    def record(self, response):
        self.responses += 1
        usage = getattr(response, 'usage', None)
        if usage is None:
            self.missing_usage += 1
            return
        tokens_in = getattr(usage, 'input_tokens', None)
        tokens_out = getattr(usage, 'output_tokens', None)
        if tokens_in is None or tokens_out is None:
            self.missing_usage += 1
            return
        self.input_tokens += int(tokens_in)
        self.output_tokens += int(tokens_out)
        details = getattr(usage, 'input_tokens_details', None)
        self.cached_tokens += min(int(tokens_in), int(getattr(details, 'cached_tokens', 0) or 0))

    def summary(self):
        return {"requests_attempted": self.calls, "responses": self.responses,
                "failed_requests": self.failed_calls, "missing_usage_responses": self.missing_usage,
                "input_tokens": self.input_tokens, "cached_input_tokens": self.cached_tokens,
                "output_tokens": self.output_tokens, "estimated_model_cost_inr": self.cost,
                "input_inr_per_million": self.input_rate, "cached_inr_per_million": self.cached_rate,
                "output_inr_per_million": self.output_rate, "budget_stopped": self.stopped}
