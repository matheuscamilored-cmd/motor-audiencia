"""Interface de terminal: moderna com `rich`, simples sem ele.

Regras de desenho: uma coisa por vez na tela, linhas curtas, cor só para
reforçar (✓ verde, ! amarelo, ✗ vermelho) e sempre o próximo passo no fim.
"""

from __future__ import annotations

import sys
from typing import Iterable

try:  # rich é opcional: sem ele, cai no modo texto simples
    from rich import box
    from rich.console import Console
    from rich.panel import Panel
    from rich.progress import (BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn,
                               TimeElapsedColumn)
    from rich.table import Table
    from rich.text import Text
    HAS_RICH = True
except ImportError:  # pragma: no cover
    HAS_RICH = False

MAX_EVENTS_PER_STAGE = 4


def _bar(score: float, width: int = 10) -> str:
    filled = round((score or 0) / 100 * width)
    return "█" * filled + "░" * (width - filled)


def _signals(signals: dict, limit: int = 4) -> str:
    items = list(signals.items())[:limit]
    text = " ".join(f"{k}×{v}" for k, v in items)
    return text + (" …" if len(signals) > limit else "")


def _origin(origin: str | None) -> str:
    labels = {"engajamento": "engajou", "intersecao": "segue"}
    return "+".join(labels.get(p, p) for p in (origin or "").split("+") if p)


class PlainUI:
    """Saída em texto puro (sem cores), boa para log de servidor e CI."""

    def __init__(self, stream=None) -> None:
        self.out = stream or sys.stdout
        self._title = ""
        self._events = 0
        self._hidden = 0

    def _p(self, text: str = "") -> None:
        print(text, file=self.out, flush=True)

    def header(self, info: dict) -> None:
        self._p("== Motor de Audiência ==")
        for k, v in info.items():
            self._p(f"  {k:<9} {v}")
        self._p()

    def stage_start(self, key, title, total=None):
        self._title, self._events, self._hidden = title, 0, 0
        self._p(f"… {title}" + (f" ({total})" if total else ""))

    def advance(self, n=1, note=None):
        pass

    def stage_end(self, summary):
        extra = f" (+{self._hidden} avisos no log)" if self._hidden else ""
        self._p(f"✓ {self._title}: {summary}{extra}")

    def event(self, message, level="info"):
        self._events += 1
        if self._events > MAX_EVENTS_PER_STAGE:
            self._hidden += 1
            return
        mark = {"warning": "!", "error": "✗"}.get(level, "·")
        self._p(f"   {mark} {message}")

    def summary(self, records: list[dict], stats: dict, paths: Iterable, next_steps: list[str],
                status: str, top: int = 10) -> None:
        self._p()
        if status != "concluida":
            self._p(f"Pausado: {stats.get('enriquecidos', 0)} perfis enriquecidos e salvos nesta execução")
        else:
            self._p(f"Resultado: {stats.get('aprovados', len(records))} aprovados de {stats.get('pontuados', 0)} pontuados")
        for i, r in enumerate(records[:top], 1):
            self._p(f"  {i:>2}. {r['score']:>5.1f}  @{r['username']:<22} {_signals(r['sinais'])}")
        for p in paths:
            self._p(f"  arquivo: {p}")
        for step in next_steps:
            self._p(f"→ {step}")

    def message(self, text: str, level: str = "info") -> None:
        self._p(text)


class RichUI:
    """Barras de progresso por estágio, tabela final e próximo passo."""

    STYLE = {"info": "cyan", "warning": "yellow", "error": "red"}
    MARK = {"info": "·", "warning": "!", "error": "✗"}

    def __init__(self, console: "Console | None" = None) -> None:
        self.console = console or Console(highlight=False)
        self.progress: Progress | None = None
        self.task = None
        self._title = ""
        self._events = 0
        self._hidden = 0

    def header(self, info: dict) -> None:
        grid = Table.grid(padding=(0, 2))
        grid.add_column(style="dim", justify="right")
        grid.add_column()
        for k, v in info.items():
            grid.add_row(k, str(v))
        self.console.print(Panel(grid, title="[bold]Motor de Audiência[/]", title_align="left",
                                 border_style="cyan", box=box.ROUNDED, padding=(0, 1), expand=False))

    def _ensure_progress(self) -> "Progress":
        if self.progress is None:
            self.progress = Progress(
                SpinnerColumn(style="cyan"),
                TextColumn("[bold]{task.description:<22}"),
                BarColumn(bar_width=24, complete_style="cyan", finished_style="green"),
                MofNCompleteColumn(),
                TimeElapsedColumn(),
                TextColumn("[dim]{task.fields[note]}"),
                console=self.console,
                transient=True,
            )
            self.progress.start()
        return self.progress

    def _stop(self) -> None:
        if self.progress is not None:
            self.progress.stop()
            self.progress = None

    def stage_start(self, key, title, total=None):
        self._title, self._events, self._hidden = title, 0, 0
        self.task = self._ensure_progress().add_task(title, total=total, note="")

    def advance(self, n=1, note=None):
        if self.progress is not None and self.task is not None:
            self.progress.update(self.task, advance=n, note=(note or "")[:24])

    def stage_end(self, summary):
        extra = f" [dim](+{self._hidden} avisos no log)[/]" if self._hidden else ""
        line = f" [green]✓[/] [bold]{self._title:<22}[/] [dim]{summary}[/]{extra}"
        if self.progress is not None:
            if self.task is not None:
                self.progress.remove_task(self.task)
                self.task = None
            self.progress.console.print(line)
        else:
            self.console.print(line)

    def event(self, message, level="info"):
        self._events += 1
        if self._events > MAX_EVENTS_PER_STAGE:
            self._hidden += 1
            return
        target = self.progress.console if self.progress is not None else self.console
        target.print(f"   [{self.STYLE.get(level, 'cyan')}]{self.MARK.get(level, '·')}[/] [dim]{Text(message).plain}[/]")

    def summary(self, records: list[dict], stats: dict, paths: Iterable, next_steps: list[str],
                status: str, top: int = 10) -> None:
        self._stop()
        if records:
            table = Table(box=box.SIMPLE_HEAD, header_style="bold", pad_edge=False,
                          title=f"Top {min(top, len(records))} leads", title_justify="left", title_style="bold")
            table.add_column("#", justify="right", style="dim")
            table.add_column("Perfil", no_wrap=True)
            table.add_column("Score", no_wrap=True)
            table.add_column("Sinais", no_wrap=True, overflow="ellipsis", max_width=30)
            table.add_column("Seguid.", justify="right")
            table.add_column("Origem", style="dim", no_wrap=True)
            for i, r in enumerate(records[:top], 1):
                color = "green" if r["score"] >= 70 else "yellow" if r["score"] >= 50 else "white"
                name = f"@{r['username']}" + (" [cyan]✔[/]" if r["verificada"] else "")
                table.add_row(str(i), name, f"[{color}]{_bar(r['score'])} {r['score']:>5.1f}[/]",
                              _signals(r["sinais"], 3), f"{r['seguidores'] or 0:,}".replace(",", "."),
                              _origin(r["origem"]))
            self.console.print(table)

        motivos = stats.get("motivos", {})
        disc = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in motivos.items() if k != "aprovado")
        if status == "concluida":
            lines = [f"[bold green]{stats.get('aprovados', len(records))}[/] aprovados de {stats.get('pontuados', 0)} pontuados"]
        else:
            lines = [f"[bold]{stats.get('enriquecidos', 0)}[/] perfis enriquecidos e salvos nesta execução"]
        if disc:
            lines.append(f"[dim]descartados: {disc}[/]")
        if stats.get("erros"):
            n = stats["erros"]
            lines.append(f"[yellow]{n} {'perfil' if n == 1 else 'perfis'} com erro[/] [dim](nova tentativa na próxima execução)[/]")
        if stats.get("repeticoes"):
            lines.append(f"[dim]{stats['repeticoes']} chamadas repetidas com backoff[/]")
        for p in paths:
            lines.append(f"[cyan]arquivo[/] {p}")
        for step in next_steps:
            lines.append(f"[bold]→[/] {step}")
        style = {"concluida": "green", "interrompida": "yellow"}.get(status, "red")
        title = {"concluida": "Pronto", "interrompida": "Pausado — dá para retomar"}.get(status, "Falhou")
        self.console.print(Panel("\n".join(lines), title=f"[bold]{title}[/]", title_align="left",
                                 border_style=style, box=box.ROUNDED, expand=False))

    def message(self, text: str, level: str = "info") -> None:
        self._stop()
        style = {"warning": "yellow", "error": "bold red"}.get(level, "")
        self.console.print(f"[{style}]{text}[/]" if style else text)


def make_ui(plain: bool = False):
    if plain or not HAS_RICH:
        return PlainUI()
    return RichUI()
