"""Orquestra uma execução: lock, execução no banco, estágios, retomada e resumo."""

from __future__ import annotations

import logging
import os
import random
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path

from .adapters import Pacing, SourceAdapter
from .lock import PidLock
from .persona import Persona
from .pipeline import (STAGES, RunContext, Settings, StopRun, run_collect, run_enrich, run_export,
                       run_filter, run_score, run_seed)
from .resilience import Pacer, RetryPolicy
from .storage import Storage

log = logging.getLogger("motor.runner")

EXIT_OK, EXIT_ERROR, EXIT_INPUT, EXIT_INTERRUPTED, EXIT_LOCKED = 0, 1, 2, 3, 4


@dataclass
class RunOptions:
    export: str = "both"
    out_dir: Path = Path("saida")
    resume: bool = False
    jitter: tuple[float, float] | None = None
    policy: RetryPolicy = field(default_factory=RetryPolicy)


@dataclass
class RunResult:
    run_id: int
    status: str                      # concluida | interrompida | falhou
    stats: dict
    records: list[dict]
    paths: list[Path]
    message: str | None = None
    resumed: bool = False


def _sigterm(signum, frame):  # pragma: no cover - depende do SO
    raise KeyboardInterrupt


def execute(persona: Persona, adapter: SourceAdapter, storage: Storage, settings: Settings,
            options: RunOptions, ui, sleep=time.sleep, rng: random.Random | None = None) -> RunResult:
    """Roda os 6 estágios. Não faz lock (quem chama faz). Seguro para testes."""
    rng = rng or random.Random()
    fonte = adapter.name
    resumed_from = storage.last_unfinished_run(persona.slug, fonte) if options.resume else None
    skip_collect = False
    if resumed_from is not None:
        run_id = int(resumed_from["id"])
        storage.resume_run(run_id, os.getpid())
        skip_collect = resumed_from["estagio"] in STAGES[1:]
        ui.event(f"retomando execução #{run_id} (parou depois de '{resumed_from['estagio'] or 'início'}')")
        log.info("retomando execução #%d (estágio %s)", run_id, resumed_from["estagio"])
    else:
        if options.resume:
            ui.event("nada para retomar; começando uma execução nova", "warning")
        params = {"min_score": settings.min_score, "max_seeds": settings.max_seeds, "limit": settings.limit,
                  "export": options.export, "dry_run": settings.dry_run}
        run_id = storage.start_run(persona.slug, persona.fingerprint, fonte, os.getpid(), params)
        log.info("execução #%d iniciada: persona=%s fonte=%s", run_id, persona.slug, fonte)

    pacing = Pacing(*options.jitter) if options.jitter else adapter.pacing
    ctx = RunContext(adapter=adapter, storage=storage, persona=persona, settings=settings, run_id=run_id,
                     pacer=Pacer(pacing, sleep=sleep, rng=rng, enabled=not settings.dry_run),
                     policy=options.policy, ui=ui, sleep=sleep, rng=rng)

    records, paths, status, message = [], [], "concluida", None
    old_handler = None
    try:
        old_handler = signal.signal(signal.SIGTERM, _sigterm)
    except ValueError:  # fora da thread principal
        pass
    try:
        if not skip_collect:
            seeds = run_seed(ctx)
            storage.set_stage(run_id, "seed")
            run_collect(ctx, seeds)
            storage.set_stage(run_id, "collect")
        run_enrich(ctx)
        storage.set_stage(run_id, "enrich")
        run_score(ctx)
        storage.set_stage(run_id, "score")
        run_filter(ctx)
        storage.set_stage(run_id, "filter")
        records, paths = run_export(ctx, options.export, options.out_dir)
        storage.set_stage(run_id, "export")
    except StopRun as exc:
        status, message = "interrompida", str(exc)
        log.warning("execução #%d interrompida: %s", run_id, exc)
    except KeyboardInterrupt:
        status, message = "interrompida", "interrompida pelo usuário"
        log.warning("execução #%d interrompida pelo usuário", run_id)
    except Exception as exc:  # erro inesperado: registra e devolve
        status, message = "falhou", f"{type(exc).__name__}: {exc}"
        log.exception("execução #%d falhou", run_id)
    finally:
        if old_handler is not None:
            signal.signal(signal.SIGTERM, old_handler)
        storage.finish_run(run_id, status, ctx.stats, message)
        log.info("execução #%d terminou: %s %s", run_id, status, ctx.stats)

    return RunResult(run_id, status, ctx.stats, records, paths, message, resumed=resumed_from is not None)


def execute_locked(lock_path: Path | None, *args, **kwargs) -> RunResult:
    if lock_path is None:
        return execute(*args, **kwargs)
    with PidLock(lock_path):
        return execute(*args, **kwargs)
