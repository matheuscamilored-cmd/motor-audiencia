"""Falha de adaptador: repetição com backoff, captura por item, parada limpa."""

import os
import random

import pytest

from motor.adapters import (AdapterError, Pacing, RateLimitedError, SourceAdapter, TransientError,
                            create_adapter)
from motor.adapters.mock import MockAdapter
from motor.lock import LockBusyError, PidLock
from motor.resilience import Pacer, RetryExhausted, RetryPolicy, call_with_retry
from motor.storage import Storage
from tests.conftest import mock


def _flaky(errors):
    state = {"n": 0}

    def fn():
        state["n"] += 1
        if errors:
            raise errors.pop(0)
        return "ok"

    return fn, state


def test_backoff_exponencial_ate_dar_certo():
    sleeps = []
    fn, state = _flaky([TransientError("caiu"), TransientError("caiu"), TransientError("caiu")])
    out = call_with_retry(fn, policy=RetryPolicy(attempts=5, base=1, factor=2, cap=100),
                          sleep=sleeps.append, rng=random.Random(0))
    assert out == "ok" and state["n"] == 4
    assert len(sleeps) == 3
    for i, s in enumerate(sleeps):          # cada espera fica em [teto/2, teto], teto = 1, 2, 4
        ceiling = 2 ** i
        assert ceiling / 2 <= s <= ceiling


def test_limite_de_uso_respeita_retry_after():
    sleeps = []
    fn, _ = _flaky([RateLimitedError(retry_after=7.5)])
    assert call_with_retry(fn, policy=RetryPolicy(), sleep=sleeps.append) == "ok"
    assert sleeps == [7.5]


def test_tentativas_esgotadas_e_erro_definitivo_nao_repete():
    fn, state = _flaky([TransientError("x")] * 10)
    with pytest.raises(RetryExhausted):
        call_with_retry(fn, policy=RetryPolicy(attempts=3, base=0), sleep=lambda s: None)
    assert state["n"] == 3
    fn, state = _flaky([AdapterError("definitivo")])
    with pytest.raises(AdapterError):
        call_with_retry(fn, policy=RetryPolicy(attempts=3, base=0), sleep=lambda s: None)
    assert state["n"] == 1


def test_jitter_fica_dentro_do_intervalo():
    waits = []
    pacer = Pacer(Pacing(0.5, 1.5), sleep=waits.append, rng=random.Random(3))
    for _ in range(200):
        pacer.wait()
    assert all(0.5 <= w <= 1.5 for w in waits) and len(set(waits)) > 100
    assert Pacer(Pacing(1, 2), sleep=waits.append, enabled=False).wait() == 0


def test_falha_de_um_item_nao_aborta_o_lote(run_pipeline, tiny_fixtures, tiny_persona):
    result, storage = run_pipeline(tiny_persona, mock(tiny_fixtures, falhar="medio"), dry_run=True)
    assert result.status == "concluida"
    states = dict(storage.conn.execute("SELECT username, etapa FROM leads").fetchall())
    assert states["medio"] == "erro" and states["quebrado"] == "erro"
    assert states["forte"] == "enriquecido" and states["sumiu"] == "enriquecido"
    assert result.stats["erros"] == 2
    assert storage.conn.execute("SELECT ultimo_erro FROM leads WHERE username='medio'").fetchone()[0]


def test_quedas_passageiras_sao_absorvidas(run_pipeline, tiny_fixtures, tiny_persona):
    adapter = mock(tiny_fixtures, taxa_falha=0.15, taxa_limite=0.05, semente=7)
    result, _ = run_pipeline(tiny_persona, adapter, dry_run=True)
    assert result.status == "concluida"
    assert result.stats.get("repeticoes", 0) > 0
    assert {r["username"] for r in result.records} >= {"forte"}


def test_disjuntor_para_quando_a_fonte_cai(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    class Down(MockAdapter):
        def get_profile(self, username):
            if username.startswith("semente"):
                return super().get_profile(username)
            raise TransientError("fora do ar")

    db = Storage(tmp_path / "m.db")
    result, _ = run_pipeline(tiny_persona, Down(fixtures=tiny_fixtures, atraso_max=0), db=db,
                             max_consecutive_failures=3)
    assert result.status == "interrompida" and "falhas seguidas" in result.message
    assert db.conn.execute("SELECT COUNT(*) FROM leads WHERE etapa='erro'").fetchone()[0] == 3


def test_sem_semente_valida_para_com_mensagem(run_pipeline, tiny_fixtures, tmp_path):
    persona = tmp_path / "p.yaml"
    persona.write_text("nome: x\npalavras_chave: [lol]\nsementes: [ninguem]\npesos: {palavras_bio: 1}\n")
    result, _ = run_pipeline(persona, mock(tiny_fixtures), dry_run=True)
    assert result.status == "interrompida" and "nenhuma semente" in result.message


def test_registro_de_adaptadores():
    assert isinstance(create_adapter("mock", atraso_max="0"), SourceAdapter)
    with pytest.raises(ValueError, match="Fonte desconhecida"):
        create_adapter("nao_existe")


def test_lock_por_pid(tmp_path):
    path = tmp_path / "motor.lock"
    path.write_text(str(os.getppid()))           # dono vivo
    with pytest.raises(LockBusyError):
        PidLock(path).acquire()
    path.write_text("999999999")                 # dono morto: lock órfão é retomado
    with PidLock(path) as lock:
        assert lock.acquired and path.read_text() == str(os.getpid())
    assert not path.exists()
