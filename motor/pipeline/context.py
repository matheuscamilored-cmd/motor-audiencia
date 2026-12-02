"""Objetos compartilhados pelos estágios do pipeline."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

from ..adapters import SourceAdapter
from ..persona import Persona
from ..resilience import Pacer, RetryPolicy
from ..storage import Storage


class StopRun(Exception):
    """Para a execução de forma limpa (checkpoint salvo, pode retomar)."""


class UI(Protocol):
    def stage_start(self, key: str, title: str, total: int | None = None) -> None: ...
    def advance(self, n: int = 1, note: str | None = None) -> None: ...
    def stage_end(self, summary: str) -> None: ...
    def event(self, message: str, level: str = "info") -> None: ...


class NullUI:
    """Interface muda (testes e uso como biblioteca)."""

    def stage_start(self, key, title, total=None): pass
    def advance(self, n=1, note=None): pass
    def stage_end(self, summary): pass
    def event(self, message, level="info"): pass


@dataclass
class Candidate:
    username: str
    seeds_followed: set[str] = field(default_factory=set)
    seeds_engaged: set[str] = field(default_factory=set)
    engagements: int = 0

    @property
    def origin(self) -> str:
        parts = []
        if self.engagements:
            parts.append("engajamento")
        if self.seeds_followed:
            parts.append("intersecao")
        return "+".join(parts) or "desconhecida"


@dataclass
class Settings:
    min_score: float
    max_seeds: int | None = None
    limit: int | None = None
    checkpoint_every: int = 25
    max_attempts: int = 3                 # tentativas por lead, somando execuções
    max_consecutive_failures: int = 15    # disjuntor do lote
    dry_run: bool = False


@dataclass
class RunContext:
    adapter: SourceAdapter
    storage: Storage
    persona: Persona
    settings: Settings
    run_id: int
    pacer: Pacer
    policy: RetryPolicy = field(default_factory=RetryPolicy)
    ui: UI = field(default_factory=NullUI)
    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.Random)
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("motor"))
    stats: dict = field(default_factory=dict)

    def bump(self, key: str, n: int = 1) -> None:
        self.stats[key] = self.stats.get(key, 0) + n
