"""Estágio 1 — seed: carrega e confere os perfis-semente da persona."""

from __future__ import annotations

from ..adapters import AdapterError, ProfileNotFoundError, VerificationRequiredError
from ..resilience import RetryExhausted, call_with_retry
from .context import RunContext, StopRun


def run_seed(ctx: RunContext) -> list[str]:
    seeds = list(ctx.persona.sementes)
    if ctx.settings.max_seeds:
        seeds = seeds[: ctx.settings.max_seeds]
    ctx.ui.stage_start("seed", "Sementes", total=len(seeds))
    valid: list[str] = []
    for username in seeds:
        try:
            profile = call_with_retry(lambda u=username: ctx.adapter.get_profile(u), policy=ctx.policy,
                                      pacer=ctx.pacer, sleep=ctx.sleep, rng=ctx.rng, label=f"semente @{username}")
            if profile.is_private:
                ctx.ui.event(f"semente @{username} é privada; seguidores podem vir incompletos", "warning")
            valid.append(profile.username.lower())
        except VerificationRequiredError as exc:
            raise StopRun("a fonte pediu verificação humana; resolva direto na fonte antes de retomar") from exc
        except ProfileNotFoundError:
            ctx.ui.event(f"semente @{username} não existe ou foi desativada; ignorada", "warning")
            ctx.log.warning("semente @%s não encontrada", username)
        except (RetryExhausted, AdapterError) as exc:
            ctx.ui.event(f"semente @{username} falhou: {exc}", "error")
            ctx.log.error("semente @%s falhou: %s", username, exc)
        ctx.ui.advance()
    ctx.stats["sementes"] = len(valid)
    ctx.log.info("seed: %d de %d sementes válidas", len(valid), len(seeds))
    ctx.ui.stage_end(f"{len(valid)} de {len(seeds)} sementes válidas")
    if not valid:
        raise StopRun("nenhuma semente válida; confira a lista 'sementes' da persona")
    return valid
