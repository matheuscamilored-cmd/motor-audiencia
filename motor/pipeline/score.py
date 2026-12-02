"""Estágio 4 — score: aderência de 0 a 100 pelos pesos da persona.

    componente(sinal) = min(acertos / saturacao, 1)
    score = 100 x soma(peso x componente) / soma(pesos)

Pontuar não chama a fonte: usa só o que está no banco. Por isso pode ser
refeito a qualquer momento (ex.: com outro --min-score) sem nova coleta.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Mapping, Sequence

from ..persona import Persona, normalize
from .context import RunContext


@lru_cache(maxsize=64)
def _patterns(keywords: tuple[str, ...]) -> tuple[tuple[str, re.Pattern], ...]:
    out = []
    for kw in keywords:
        body = r"\s+".join(re.escape(part) for part in normalize(kw).split())
        out.append((kw, re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])")))
    return tuple(out)


def keyword_hits(text: str | None, keywords: Sequence[str]) -> Counter:
    """Quantas vezes cada termo aparece (sem acento, sem caixa, palavra inteira)."""
    norm = normalize(text)
    hits: Counter = Counter()
    if not norm:
        return hits
    for kw, pattern in _patterns(tuple(keywords)):
        n = len(pattern.findall(norm))
        if n:
            hits[kw] = n
    return hits


@dataclass(frozen=True)
class ScoreResult:
    score: float
    signals: dict[str, int]          # termo -> quantidade (bio + posts)
    raw: dict[str, float]            # sinal -> acertos brutos
    components: dict[str, float]     # sinal -> 0..1


def score_lead(persona: Persona, lead: Mapping) -> ScoreResult:
    """Função pura. `lead` precisa de: bio, nome_exibido, categoria, legendas,
    engajamentos, sementes_seguidas (listas podem vir como JSON)."""
    captions = lead.get("legendas") or []
    if isinstance(captions, str):
        captions = json.loads(captions or "[]")
    followed = lead.get("sementes_seguidas") or []
    if isinstance(followed, str):
        followed = json.loads(followed or "[]")

    bio_hits = keyword_hits(f"{lead.get('nome_exibido') or ''} {lead.get('bio') or ''}", persona.palavras_chave)
    post_hits: Counter = Counter()
    for caption in captions:
        post_hits.update(keyword_hits(caption, persona.palavras_chave))

    targets = {normalize(c).strip() for c in persona.categorias_alvo}
    raw = {
        "palavras_bio": float(len(bio_hits)),
        "palavras_posts": float(sum(post_hits.values())),
        "engajamento": float(lead.get("engajamentos") or 0),
        "intersecao_sementes": float(len(followed)),
        "categoria": 1.0 if normalize(lead.get("categoria")).strip() in targets and targets else 0.0,
    }
    components = {k: min(raw[k] / persona.saturacao[k], 1.0) for k in raw}
    total_weight = sum(persona.pesos.values())
    score = 100.0 * sum(persona.pesos[k] * components[k] for k in raw) / total_weight
    signals = dict(sorted((bio_hits + post_hits).items(), key=lambda kv: (-kv[1], kv[0])))
    return ScoreResult(round(score, 1), signals, raw, components)


def run_score(ctx: RunContext) -> int:
    rows = ctx.storage.enriched(ctx.persona.slug, ctx.adapter.name)
    ctx.ui.stage_start("score", "Pontuação", total=len(rows))
    updates = []
    for row in rows:
        result = score_lead(ctx.persona, dict(row))
        updates.append((row["chave"], result.score, result.signals))
        ctx.ui.advance()
    ctx.storage.save_scores(updates)
    ctx.stats["pontuados"] = len(updates)
    avg = sum(u[1] for u in updates) / len(updates) if updates else 0
    ctx.log.info("score: %d leads pontuados (média %.1f)", len(updates), avg)
    ctx.ui.stage_end(f"{len(updates)} leads pontuados · média {avg:.1f}")
    return len(updates)
