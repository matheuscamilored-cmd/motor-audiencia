"""Fixtures dos testes. Tudo roda sem rede: qualquer conexão de socket falha."""

from __future__ import annotations

import json
import random
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from motor.adapters.mock import MockAdapter  # noqa: E402
from motor.persona import load_persona  # noqa: E402
from motor.pipeline import NullUI, Settings  # noqa: E402
from motor.resilience import RetryPolicy  # noqa: E402
from motor.runner import RunOptions, execute  # noqa: E402
from motor.storage import Storage  # noqa: E402

EXAMPLE_PERSONA = ROOT / "personas" / "exemplo_games.yaml"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Prova que nada usa rede: abrir conexão levanta erro."""

    def guard(*args, **kwargs):
        raise RuntimeError("teste tentou usar a rede")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)


def _post(pid: str, caption: str) -> dict:
    return {"post_id": pid, "caption": caption, "likes": 10, "comments": 1}


@pytest.fixture
def tiny_fixtures(tmp_path) -> Path:
    """Mundo pequeno e conhecido: 2 sementes, 7 candidatos."""
    perfis = [
        {"username": "semente_a", "bio": "LoL", "followers": 9000, "status": "ativa"},
        {"username": "semente_b", "bio": "League of Legends", "followers": 8000, "status": "ativa"},
        # forte: bio com 3 termos, posts com termos, segue as 2 sementes, engajou 2x, categoria alvo
        {"username": "forte", "display_name": "Forte", "bio": "main jungle | elo ouro", "followers": 500,
         "following": 100, "posts_count": 40, "category": "Gamer", "public_email": "forte@example.com",
         "public_phone": "+55 00 91234-5678", "status": "ativa",
         "posts": [_post("f1", "build nova de jungle"), _post("f2", "#lol duo?"), _post("f3", "ranqueada hoje")]},
        # médio: 1 termo na bio, segue 1 semente
        {"username": "medio", "bio": "jogo lol às vezes", "followers": 300, "category": "Blog pessoal",
         "status": "ativa", "posts": [_post("m1", "café da manhã")]},
        # fraco: nada a ver, segue 1 semente
        {"username": "fraco", "bio": "receitas de bolo", "followers": 2000, "status": "ativa",
         "posts": [_post("w1", "bolo de cenoura")]},
        # privado com bio forte
        {"username": "privado", "bio": "main adc elo diamante duo", "followers": 100, "is_private": True,
         "status": "privada", "category": "Gamer"},
        # desativado
        {"username": "sumiu", "bio": "lol", "status": "desativada"},
        # injeção de fórmula na bio (CSV)
        {"username": "planilha", "bio": "=HYPERLINK(\"http://x\") main jungle elo build", "followers": 50,
         "category": "Gamer", "status": "ativa", "posts": [_post("p1", "lol lol lol")]},
        # sempre falha
        {"username": "quebrado", "bio": "lol", "status": "ativa", "_falha": "permanente"},
    ]
    grafo = {
        "seguidores": {
            "semente_a": ["forte", "medio", "privado", "sumiu", "planilha", "quebrado", "SEMENTE_B"],
            "semente_b": ["forte", "fraco", "@Forte"],
        },
        "engajamento": {
            "semente_a": [{"username": "forte", "kind": "curtida", "post_id": "a1", "text": ""}],
            "semente_b": [{"username": "Forte", "kind": "comentario", "post_id": "b1", "text": "boa"},
                          {"username": "planilha", "kind": "curtida", "post_id": "b1", "text": ""}],
        },
    }
    d = tmp_path / "fixtures"
    d.mkdir()
    (d / "perfis.json").write_text(json.dumps({"perfis": perfis}), encoding="utf-8")
    (d / "grafo.json").write_text(json.dumps(grafo), encoding="utf-8")
    return d


@pytest.fixture
def tiny_persona(tmp_path) -> Path:
    path = tmp_path / "teste.yaml"
    path.write_text(
        """
nome: Persona de teste
palavras_chave: [lol, league of legends, ranqueada, elo, main, build, jungle, adc, duo, md10, riot]
sementes: [semente_a, semente_b, semente_inexistente]
categorias_alvo: [Gamer]
pesos: {palavras_bio: 30, palavras_posts: 20, engajamento: 20, intersecao_sementes: 20, categoria: 10}
saturacao: {palavras_bio: 3, palavras_posts: 6, engajamento: 3, intersecao_sementes: 3, categoria: 1}
score_minimo: 40
""",
        encoding="utf-8",
    )
    return path


class Spy:
    """Embrulha um adaptador e anota cada get_profile chamado."""

    def __init__(self, inner):
        self.inner = inner
        self.profiles: list[str] = []

    def __getattr__(self, name):
        return getattr(self.inner, name)


@pytest.fixture
def run_pipeline(tmp_path):
    """Roda o pipeline inteiro e devolve (resultado, storage, adaptador)."""

    def _run(persona_path, adapter, *, db=None, resume=False, min_score=None, limit=None,
             dry_run=False, max_consecutive_failures=15):
        persona = load_persona(persona_path)
        storage = db if isinstance(db, Storage) else Storage(db or ":memory:")
        settings = Settings(min_score=persona.score_minimo if min_score is None else min_score, limit=limit,
                            checkpoint_every=2, dry_run=dry_run,
                            max_consecutive_failures=max_consecutive_failures)
        options = RunOptions(export="both", out_dir=tmp_path / "saida", resume=resume,
                             policy=RetryPolicy(attempts=3, base=0.0))
        result = execute(persona, adapter, storage, settings, options, NullUI(),
                         sleep=lambda s: None, rng=random.Random(1))
        return result, storage

    return _run


def mock(fixtures: Path | None = None, **opts) -> MockAdapter:
    return MockAdapter(fixtures=fixtures, atraso_max=0, **opts)
