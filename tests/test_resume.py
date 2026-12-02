"""Retomada: execução interrompida continua de onde parou, sem reprocessar."""

from collections import Counter

from motor.adapters.mock import MockAdapter
from motor.storage import Storage
from tests.conftest import mock


class CountingMock(MockAdapter):
    """Mock que anota cada perfil pedido e pode cair no meio (Ctrl+C)."""

    def __init__(self, *a, interrupt_after: int | None = None, **kw):
        super().__init__(*a, **kw)
        self.asked: list[str] = []
        self.interrupt_after = interrupt_after

    def get_profile(self, username):
        if self.interrupt_after is not None and len(self.asked) >= self.interrupt_after:
            raise KeyboardInterrupt
        self.asked.append(username)
        return super().get_profile(username)


def test_verificacao_para_e_resume_termina_sem_repetir(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    db = Storage(tmp_path / "motor.db")
    # 2 sementes(+1 inexistente)=3 chamadas, coleta=4 chamadas; depois 3 chamadas de enriquecimento
    first_adapter = CountingMock(fixtures=tiny_fixtures, atraso_max=0, verificacao_apos=10)
    first, _ = run_pipeline(tiny_persona, first_adapter, db=db)
    assert first.status == "interrompida"
    assert "verificação" in first.message
    enriched_before = {r["username"] for r in db.enriched("teste")}
    assert enriched_before, "algo deveria ter sido salvo antes da parada"

    second_adapter = CountingMock(fixtures=tiny_fixtures, atraso_max=0)
    second, _ = run_pipeline(tiny_persona, second_adapter, db=db, resume=True)
    assert second.status == "concluida"
    assert second.resumed and second.run_id == first.run_id
    # nenhum perfil já enriquecido foi pedido de novo, e a coleta não foi refeita
    assert not enriched_before & {u.lower() for u in second_adapter.asked}
    assert "semente_a" not in second_adapter.asked
    assert tuple(db.conn.execute("SELECT COUNT(*), COUNT(DISTINCT chave) FROM leads").fetchone()) == (7, 7)
    runs = db.conn.execute("SELECT id, status FROM runs").fetchall()
    assert [(r["id"], r["status"]) for r in runs] == [(first.run_id, "concluida")]


def test_ctrl_c_no_meio_e_retomada(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    db = Storage(tmp_path / "motor.db")
    a1 = CountingMock(fixtures=tiny_fixtures, atraso_max=0, interrupt_after=5)  # 3 sementes + 2 leads
    r1, _ = run_pipeline(tiny_persona, a1, db=db)
    assert r1.status == "interrompida"
    assert db.get_run(r1.run_id)["status"] == "interrompida"

    a2 = CountingMock(fixtures=tiny_fixtures, atraso_max=0)
    r2, _ = run_pipeline(tiny_persona, a2, db=db, resume=True)
    assert r2.status == "concluida"
    every_call = Counter(u.lower() for u in a1.asked[3:] + a2.asked)  # tira as sementes
    repeated = {u for u, n in every_call.items() if n > 1 and u != "quebrado"}
    assert repeated == set()
    assert len(r2.records) == len(run_pipeline(tiny_persona, mock(tiny_fixtures), dry_run=True)[0].records)


def test_resume_sem_execucao_pendente_comeca_nova(run_pipeline, tiny_fixtures, tiny_persona):
    result, _ = run_pipeline(tiny_persona, mock(tiny_fixtures), resume=True)
    assert result.status == "concluida" and not result.resumed


def test_lead_com_erro_tem_limite_de_tentativas(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    db = Storage(tmp_path / "motor.db")
    for _ in range(5):
        run_pipeline(tiny_persona, mock(tiny_fixtures), db=db)
    row = db.conn.execute("SELECT etapa, tentativas FROM leads WHERE username='quebrado'").fetchone()
    assert (row["etapa"], row["tentativas"]) == ("erro", 3)  # Settings.max_attempts
