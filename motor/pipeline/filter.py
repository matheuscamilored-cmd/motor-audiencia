"""Estágio 5 — filter: aplica o corte e remove privados/desativados conforme a persona."""

from __future__ import annotations

from typing import Mapping

from ..persona import Persona
from .context import RunContext


def decide(persona: Persona, lead: Mapping, min_score: float) -> tuple[str, str | None]:
    """Função pura: devolve ('aprovado'|'descartado', motivo)."""
    status_conta = lead.get("status_conta")
    if status_conta == "desativada" and persona.remover_desativados:
        return "descartado", "conta desativada"
    if (status_conta == "privada" or lead.get("conta_privada")) and persona.remover_privados:
        return "descartado", "conta privada"
    score = lead.get("score")
    if score is None:
        return "descartado", "sem score"
    if score < min_score:
        return "descartado", f"score {score:.1f} abaixo do corte {min_score:.0f}"
    return "aprovado", None


def _bucket(reason: str | None) -> str:
    if reason is None:
        return "aprovado"
    if reason.startswith("score"):
        return "abaixo_do_corte"
    return reason.replace("conta ", "").replace(" ", "_")


def run_filter(ctx: RunContext) -> dict[str, int]:
    rows = ctx.storage.enriched(ctx.persona.slug, ctx.adapter.name)
    ctx.ui.stage_start("filter", "Filtro", total=len(rows))
    updates, reasons = [], {}
    for row in rows:
        status, reason = decide(ctx.persona, dict(row), ctx.settings.min_score)
        updates.append((row["chave"], status, reason))
        bucket = _bucket(reason)
        reasons[bucket] = reasons.get(bucket, 0) + 1
        ctx.ui.advance()
    ctx.storage.save_filter(updates)
    approved = sum(1 for _, st, _ in updates if st == "aprovado")
    ctx.stats.update(aprovados=approved, descartados=len(updates) - approved, motivos=reasons)
    ctx.log.info("filter: %d aprovados, %d descartados (%s)", approved, len(updates) - approved, reasons)
    ctx.ui.stage_end(f"{approved} aprovados · {len(updates) - approved} descartados (corte {ctx.settings.min_score:.0f})")
    return {"aprovados": approved, "descartados": len(updates) - approved}
