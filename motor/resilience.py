"""Ritmo entre chamadas (jitter) e repetição com backoff exponencial.

Política (o motor decide, o adaptador só sinaliza):
  RateLimitedError ......... espera `retry_after` (ou backoff) e repete
  TransientError ........... backoff exponencial com jitter e repete
  ProfileNotFoundError ..... não repete (o perfil sumiu)
  VerificationRequiredError  não repete e NÃO contorna: para a execução
  AdapterError ............. não repete; o item falha e o lote segue
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

from .adapters import Pacing, RateLimitedError, TransientError

log = logging.getLogger("motor.resiliencia")
T = TypeVar("T")


class Pacer:
    """Sorteia um atraso uniforme entre chamadas para respeitar o ritmo da fonte."""

    def __init__(self, pacing: Pacing, sleep: Callable[[float], None] = time.sleep,
                 rng: random.Random | None = None, enabled: bool = True) -> None:
        self.min = max(0.0, pacing.min_delay)
        self.max = max(self.min, pacing.max_delay)
        self.sleep = sleep
        self.rng = rng or random.Random()
        self.enabled = enabled
        self.total_wait = 0.0

    def wait(self) -> float:
        if not self.enabled or self.max <= 0:
            return 0.0
        delay = self.rng.uniform(self.min, self.max)
        self.total_wait += delay
        self.sleep(delay)
        return delay


@dataclass
class RetryPolicy:
    attempts: int = 5          # tentativas totais por chamada
    base: float = 1.0          # segundos da 1ª espera
    factor: float = 2.0        # multiplicador por tentativa
    cap: float = 120.0         # teto de cada espera

    def delay(self, attempt: int, rng: random.Random) -> float:
        """Backoff exponencial com jitter: uniforme em [teto/2, teto], teto = min(cap, base*factor^(n-1))."""
        ceiling = min(self.cap, self.base * (self.factor ** (attempt - 1)))
        return rng.uniform(ceiling / 2, ceiling)


class RetryExhausted(Exception):
    """A chamada falhou em todas as tentativas por erro passageiro."""


def call_with_retry(fn: Callable[[], T], *, policy: RetryPolicy, pacer: Pacer | None = None,
                    sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None,
                    label: str = "chamada", on_retry: Callable[[str], None] | None = None) -> T:
    rng = rng or random.Random()
    last: Exception | None = None
    for attempt in range(1, policy.attempts + 1):
        if pacer:
            pacer.wait()
        try:
            return fn()
        except RateLimitedError as exc:
            last = exc
            wait = exc.retry_after if exc.retry_after is not None else policy.delay(attempt, rng)
            kind = "limite de uso"
        except TransientError as exc:
            last = exc
            wait = policy.delay(attempt, rng)
            kind = "falha passageira"
        if attempt == policy.attempts:
            break
        log.warning("%s em %s (tentativa %d/%d): %s. Nova tentativa em %.2fs",
                    kind, label, attempt, policy.attempts, last, wait)
        if on_retry:
            on_retry(kind)
        sleep(wait)
    raise RetryExhausted(f"{label}: {policy.attempts} tentativas sem sucesso ({last})") from last
