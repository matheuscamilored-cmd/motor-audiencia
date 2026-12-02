"""Estágio 3 — enrich: todos os campos públicos de cada candidato.

- Só pega leads ainda não enriquecidos (retomada sem reprocessar).
- Erro num item não aborta o lote: o lead fica `erro` e é tentado de novo
  numa próxima execução, até `max_attempts`.
- Checkpoint a cada N registros.
- Verificação exigida pela fonte, ou falhas seguidas demais: para tudo de
  forma limpa e deixa a execução pronta para `--resume`.
"""

from __future__ import annotations

from ..adapters import AdapterError, ProfileNotFoundError, VerificationRequiredError
from ..resilience import RetryExhausted, call_with_retry
from .context import RunContext, StopRun


def run_enrich(ctx: RunContext) -> dict[str, int]:
    s, p = ctx.settings, ctx.persona
    pending = ctx.storage.pending_enrichment(p.slug, ctx.adapter.name, s.max_attempts, s.limit)
    ctx.ui.stage_start("enrich", "Enriquecimento", total=len(pending))
    done = errors = gone = consecutive = 0

    def checkpoint() -> None:
        ctx.storage.checkpoint(ctx.run_id, done + gone, ctx.stats)
        ctx.log.info("checkpoint: %d enriquecidos, %d desativados, %d erros", done, gone, errors)

    try:
        for i, row in enumerate(pending, start=1):
            key, username = row["chave"], row["username"]
            try:
                profile = call_with_retry(lambda: ctx.adapter.get_profile(username), policy=ctx.policy,
                                          pacer=ctx.pacer, sleep=ctx.sleep, rng=ctx.rng, label=f"perfil @{username}",
                                          on_retry=lambda k: ctx.bump("repeticoes"))
                captions: list[str] = []
                if not profile.is_private:
                    posts = call_with_retry(lambda: ctx.adapter.get_recent_posts(username, limit=p.posts_por_perfil),
                                            policy=ctx.policy, pacer=ctx.pacer, sleep=ctx.sleep, rng=ctx.rng,
                                            label=f"posts de @{username}", on_retry=lambda k: ctx.bump("repeticoes"))
                    captions = [post.caption for post in posts if post.caption]
                ctx.storage.save_enrichment(key, profile, captions, ctx.run_id, keep_contact=p.coletar_contato)
                done += 1
                consecutive = 0
            except VerificationRequiredError as exc:
                ctx.log.error("verificação exigida em @%s: %s", username, exc)
                raise StopRun("a fonte pediu verificação humana; resolva direto na fonte antes de retomar") from exc
            except ProfileNotFoundError as exc:
                ctx.storage.mark_deactivated(key, ctx.run_id, str(exc))
                gone += 1
                consecutive = 0
            except (RetryExhausted, AdapterError) as exc:
                ctx.storage.mark_error(key, str(exc))
                errors += 1
                consecutive += 1
                ctx.log.error("falha ao enriquecer @%s: %s", username, exc)
                ctx.ui.event(f"@{username}: {exc}", "error")
                if consecutive >= s.max_consecutive_failures:
                    raise StopRun(f"{consecutive} falhas seguidas; a fonte parece fora do ar")
            ctx.stats.update(enriquecidos=done, desativados=gone, erros=errors)
            ctx.ui.advance(note=f"@{username}")
            if i % s.checkpoint_every == 0:
                checkpoint()
    finally:
        ctx.stats.update(enriquecidos=done, desativados=gone, erros=errors)
        checkpoint()

    ctx.ui.stage_end(f"{done} enriquecidos · {gone} desativados · {errors} com erro")
    return {"enriquecidos": done, "desativados": gone, "erros": errors}
