"""Estágio 6 — export: CSV e JSON ordenados por score (maior primeiro)."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Iterable, Mapping

from ..persona import Persona
from .context import RunContext

COLUMNS = [
    "username", "nome_exibido", "bio", "seguidores", "seguindo", "total_posts", "conta_privada",
    "verificada", "categoria", "link_externo", "email_publico", "telefone_publico", "sinais",
    "score", "origem", "sementes_relacionadas", "data_coleta", "status", "status_conta", "fonte",
]

_PHONE = re.compile(r"^\+?[\d\s().-]+$")


def lead_to_record(row: Mapping) -> dict:
    """Linha do banco -> registro de saída com tipos nativos."""
    followed = json.loads(row.get("sementes_seguidas") or "[]")
    engaged = json.loads(row.get("sementes_engajadas") or "[]")
    return {
        "username": row["username"],
        "nome_exibido": row.get("nome_exibido"),
        "bio": row.get("bio"),
        "seguidores": row.get("seguidores"),
        "seguindo": row.get("seguindo"),
        "total_posts": row.get("total_posts"),
        "conta_privada": bool(row.get("conta_privada")),
        "verificada": bool(row.get("verificada")),
        "categoria": row.get("categoria"),
        "link_externo": row.get("link_externo"),
        "email_publico": row.get("email_publico"),
        "telefone_publico": row.get("telefone_publico"),
        "sinais": json.loads(row.get("sinais") or "{}"),
        "score": row.get("score"),
        "origem": row.get("origem"),
        "sementes_relacionadas": sorted(set(followed) | set(engaged)),
        "data_coleta": row.get("enriquecido_em"),
        "status": row.get("status"),
        "status_conta": row.get("status_conta"),
        "fonte": row.get("fonte"),
    }


def sort_records(records: Iterable[dict]) -> list[dict]:
    return sorted(records, key=lambda r: (-(r["score"] or 0), -(r["seguidores"] or 0), r["username"]))


def _csv_safe(value) -> str:
    """Evita injeção de fórmula ao abrir o CSV numa planilha (bio vem de terceiros)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "sim" if value else "nao"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        value = "; ".join(f"{k}:{v}" for k, v in value.items())
    elif isinstance(value, list):
        value = ", ".join(value)
    text = str(value).replace("\r", " ").replace("\n", " ")
    if text[:1] in ("=", "+", "-", "@", "\t") and not _PHONE.match(text):
        text = "'" + text
    return text


def write_csv(records: list[dict], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        for r in records:
            writer.writerow({c: _csv_safe(r.get(c)) for c in COLUMNS})
    return path


def write_json(records: list[dict], path: Path, persona: Persona, min_score: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "persona": {"id": persona.slug, "nome": persona.nome, "score_minimo": min_score},
        "gerado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": len(records),
        "campos": COLUMNS,
        "leads": records,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def export_leads(rows: Iterable[Mapping], persona: Persona, fmt: str, out_dir: Path,
                 min_score: float, stamp: str | None = None, run_id: int | None = None) -> list[Path]:
    records = sort_records(lead_to_record(dict(r)) for r in rows)
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = f"_exec{run_id}" if run_id is not None else ""
    base = out_dir / f"{persona.slug}{tag}_{stamp}"
    paths = []
    if fmt in ("csv", "both"):
        paths.append(write_csv(records, base.with_suffix(".csv")))
    if fmt in ("json", "both"):
        paths.append(write_json(records, base.with_suffix(".json"), persona, min_score))
    return paths


def run_export(ctx: RunContext, fmt: str, out_dir: Path) -> tuple[list[dict], list[Path]]:
    rows = ctx.storage.approved(ctx.persona.slug)
    records = sort_records(lead_to_record(dict(r)) for r in rows)
    ctx.ui.stage_start("export", "Exportação", total=1)
    if ctx.settings.dry_run:
        ctx.ui.advance()
        label = {"csv": "CSV", "json": "JSON", "both": "CSV e JSON"}[fmt]
        ctx.ui.stage_end(f"simulação: {len(records)} leads iriam para {label}; nada gravado")
        return records, []
    paths = export_leads(rows, ctx.persona, fmt, out_dir, ctx.settings.min_score, run_id=ctx.run_id)
    ctx.ui.advance()
    ctx.log.info("export: %d leads -> %s", len(records), ", ".join(map(str, paths)))
    ctx.ui.stage_end(f"{len(records)} leads exportados")
    return records, paths
