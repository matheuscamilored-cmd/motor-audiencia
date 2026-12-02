"""Estágio 2 — collect: candidatos por engajamento e por interseção de seguidores."""

from __future__ import annotations

from ..adapters import AdapterError, VerificationRequiredError
from ..resilience import RetryExhausted, call_with_retry
from .context import Candidate, RunContext, StopRun


def build_candidates(seeds: list[str], engagers: dict[str, list], followers: dict[str, list[str]]) -> dict[str, Candidate]:
    """Função pura: junta engajamento e seguidores em candidatos únicos."""
    seed_set = {s.lower() for s in seeds}
    out: dict[str, Candidate] = {}

    def get(u: str) -> Candidate | None:
        u = u.strip().lstrip("@").lower()
        if not u or u in seed_set:
            return None
        return out.setdefault(u, Candidate(username=u))

    for seed, items in engagers.items():
        for eng in items:
            c = get(eng.username)
            if c:
                c.engagements += 1
                c.seeds_engaged.add(seed)
    for seed, names in followers.items():
        for name in names:
            c = get(name)
            if c:
                c.seeds_followed.add(seed)
    return out


def run_collect(ctx: RunContext, seeds: list[str]) -> list[Candidate]:
    p = ctx.persona
    ctx.ui.stage_start("collect", "Coleta de candidatos", total=len(seeds) * 2)
    engagers: dict[str, list] = {}
    followers: dict[str, list[str]] = {}
    for seed in seeds:
        jobs = (
            ("engajamento", engagers,
             lambda s=seed: list(ctx.adapter.iter_engagers(s, max_posts=p.posts_por_perfil, limit=p.engajadores_por_semente))),
            ("seguidores", followers,
             lambda s=seed: list(ctx.adapter.iter_followers(s, limit=p.seguidores_por_semente))),
        )
        for label, target, fn in jobs:
            try:
                target[seed] = call_with_retry(fn, policy=ctx.policy, pacer=ctx.pacer, sleep=ctx.sleep,
                                               rng=ctx.rng, label=f"{label} de @{seed}",
                                               on_retry=lambda k: ctx.bump("repeticoes"))
            except VerificationRequiredError as exc:
                raise StopRun("a fonte pediu verificação humana; resolva direto na fonte antes de retomar") from exc
            except (RetryExhausted, AdapterError) as exc:
                ctx.bump("falhas_coleta")
                ctx.ui.event(f"{label} de @{seed} falhou: {exc}", "error")
                ctx.log.error("%s de @%s falhou: %s", label, seed, exc)
            ctx.ui.advance()

    candidates = list(build_candidates(seeds, engagers, followers).values())
    new, existing = ctx.storage.upsert_candidates(p.slug, ctx.adapter.name, candidates, ctx.run_id)
    ctx.stats.update(candidatos=len(candidates), candidatos_novos=new, candidatos_repetidos=existing)
    ctx.log.info("collect: %d candidatos (%d novos, %d já no banco)", len(candidates), new, existing)
    ctx.ui.stage_end(f"{len(candidates)} candidatos · {new} novos · {existing} já conhecidos")
    return candidates
