import logging
from contextlib import contextmanager
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Histogram

log = logging.getLogger("uvicorn.error")


class Telemetry:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.duration = Histogram(
            "transfertrace_stage_seconds", "Stage duration", ["stage"], registry=self.registry
        )
        self.briefs = Counter(
            "transfertrace_briefs", "Brief outcome", ["outcome"], registry=self.registry
        )
        self.tokens = Counter(
            "transfertrace_model_tokens",
            "Provider-reported tokens",
            ["kind"],
            registry=self.registry,
        )

    @contextmanager
    def stage(self, stage: str):
        started = perf_counter()
        try:
            yield
        finally:
            elapsed = perf_counter() - started
            self.duration.labels(stage).observe(elapsed)
            log.info("stage=%s elapsed_ms=%.1f", stage, elapsed * 1000)
