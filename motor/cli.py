"""Linha de comando do motor."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .adapters import DEFAULT_SOURCE, REGISTRY, create_adapter
from .lock import LockBusyError
from .logsetup import setup_logging
from .persona import PersonaError, load_persona
from .pipeline import Settings
from .resilience import RetryPolicy
from .runner import (EXIT_ERROR, EXIT_INPUT, EXIT_INTERRUPTED, EXIT_LOCKED, EXIT_OK, RunOptions,
                     execute_locked)
from .storage import Storage
from .ui import make_ui


def _key_value(text: str) -> tuple[str, str]:
    if "=" not in text:
        raise argparse.ArgumentTypeError("use chave=valor")
    key, value = text.split("=", 1)
    return key.strip(), value.strip()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="run.py",
        description="Descobre e pontua perfis públicos que aderem a uma persona.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "exemplos:\n"
            "  python run.py --persona personas/exemplo_games.yaml --dry-run\n"
            "  python run.py --persona personas/exemplo_games.yaml --min-score 60 --export csv\n"
            "  python run.py --persona personas/exemplo_games.yaml --resume\n"
        ),
    )
    main = ap.add_argument_group("principal")
    main.add_argument("--persona", help="arquivo YAML da persona (obrigatório)")
    main.add_argument("--min-score", type=float, help="corte mínimo 0-100 (padrão: o da persona)")
    main.add_argument("--max-seeds", type=int, help="usa no máximo N sementes")
    main.add_argument("--limit", type=int, help="enriquece no máximo N perfis nesta execução")
    main.add_argument("--export", choices=("csv", "json", "both"), default="both", help="formato de saída (padrão: both)")
    main.add_argument("--resume", action="store_true", help="continua a última execução interrompida")
    main.add_argument("--dry-run", action="store_true", help="simula tudo em memória: não grava banco nem arquivos")

    adv = ap.add_argument_group("avançado")
    adv.add_argument("--fonte", default=DEFAULT_SOURCE,
                     help=f"adaptador da fonte: {', '.join(sorted(REGISTRY))} ou pacote.modulo:Classe (padrão: {DEFAULT_SOURCE})")
    adv.add_argument("--fonte-opt", type=_key_value, action="append", default=[], metavar="CHAVE=VALOR",
                     help="opção repassada ao adaptador (pode repetir)")
    adv.add_argument("--db", default="data/motor.db", help="banco SQLite (padrão: data/motor.db)")
    adv.add_argument("--saida", default="saida", help="pasta dos arquivos exportados (padrão: saida)")
    adv.add_argument("--log-dir", default="logs", help="pasta do log (padrão: logs)")
    adv.add_argument("--checkpoint", type=int, default=25, metavar="N", help="checkpoint a cada N registros")
    adv.add_argument("--tentativas", type=int, default=5, metavar="N", help="tentativas por chamada com backoff")
    adv.add_argument("--jitter", type=float, nargs=2, metavar=("MIN", "MAX"),
                     help="atraso aleatório entre chamadas, em segundos (padrão: o do adaptador)")
    adv.add_argument("--esquecer", metavar="USERNAME", help="LGPD: apaga um titular do banco e sai")
    adv.add_argument("--texto", action="store_true", help="saída em texto simples, sem cores")
    adv.add_argument("--verbose", action="store_true", help="mostra o log também no terminal")
    adv.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ui = make_ui(plain=args.texto)

    if args.esquecer:
        storage = Storage(args.db)
        n = storage.forget(args.esquecer)
        storage.close()
        ui.message(f"@{args.esquecer.lstrip('@')}: {n} registro(s) apagado(s) de {args.db}")
        return EXIT_OK

    if not args.persona:
        ui.message("Faltou a persona. Exemplo: python run.py --persona personas/exemplo_games.yaml --dry-run", "error")
        return EXIT_INPUT
    try:
        persona = load_persona(args.persona)
    except PersonaError as exc:
        ui.message(f"Persona inválida: {exc}", "error")
        return EXIT_INPUT

    min_score = persona.score_minimo if args.min_score is None else args.min_score
    if not 0 <= min_score <= 100:
        ui.message("--min-score precisa estar entre 0 e 100", "error")
        return EXIT_INPUT
    for name in ("max_seeds", "limit", "checkpoint", "tentativas"):
        value = getattr(args, name)
        if value is not None and value < 1:
            ui.message(f"--{name.replace('_', '-')} precisa ser 1 ou mais", "error")
            return EXIT_INPUT

    log_path = setup_logging(args.log_dir, args.verbose)
    try:
        adapter = create_adapter(args.fonte, **dict(args.fonte_opt))
    except Exception as exc:
        ui.message(f"Não consegui abrir a fonte '{args.fonte}': {exc}", "error")
        return EXIT_INPUT

    settings = Settings(min_score=min_score, max_seeds=args.max_seeds, limit=args.limit,
                        checkpoint_every=args.checkpoint, dry_run=args.dry_run)
    options = RunOptions(export=args.export, out_dir=Path(args.saida), resume=args.resume,
                         jitter=tuple(args.jitter) if args.jitter else None,
                         policy=RetryPolicy(attempts=args.tentativas))

    if hasattr(ui, "header"):
        ui.header({
            "Persona": persona.nome,
            "Fonte": adapter.name,
            "Modo": "simulação (nada é gravado)" if args.dry_run else ("retomada" if args.resume else "execução"),
            "Corte": f"{min_score:.0f} de 100",
            "Banco": "memória" if args.dry_run else args.db,
        })

    storage = Storage(":memory:" if args.dry_run else args.db)
    lock_path = None if args.dry_run else Path(args.db).with_suffix(".lock")
    try:
        result = execute_locked(lock_path, persona, adapter, storage, settings, options, ui)
    except LockBusyError as exc:
        ui.message(f"Outra execução está rodando (PID {exc.pid}). Espere ela terminar.", "error")
        return EXIT_LOCKED
    finally:
        adapter.close()
        storage.close()

    base_cmd = f"python run.py --persona {args.persona}"
    steps: list[str] = []
    if result.status == "interrompida":
        steps.append(f"Motivo: {result.message}")
        steps.append(f"Para continuar: {base_cmd} --resume")
    elif result.status == "falhou":
        steps.append(f"Erro: {result.message}")
        steps.append(f"Detalhes no log: {log_path}")
    elif args.dry_run:
        steps.append(f"Para gravar de verdade: {base_cmd}")
    elif result.stats.get("erros"):
        steps.append(f"Para tentar de novo os perfis com erro: {base_cmd}")
    ui.summary(result.records, result.stats, result.paths, steps, result.status)

    return {"concluida": EXIT_OK, "interrompida": EXIT_INTERRUPTED}.get(result.status, EXIT_ERROR)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
