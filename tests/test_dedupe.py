"""Dedupe: um lead por chave, mesmo vindo de várias sementes ou execuções."""

from motor.adapters import Engagement
from motor.pipeline import build_candidates
from motor.storage import Storage
from tests.conftest import mock


def test_candidato_repetido_vira_um_so():
    engagers = {"a": [Engagement("Forte", "curtida", "p1"), Engagement("forte", "comentario", "p2")],
                "b": [Engagement("@FORTE", "curtida", "p3")]}
    followers = {"a": ["forte", "outro", "b"], "b": ["forte"]}
    cands = build_candidates(["a", "b"], engagers, followers)
    assert set(cands) == {"forte", "outro"}          # semente "b" não vira candidata
    forte = cands["forte"]
    assert forte.engagements == 3
    assert forte.seeds_followed == {"a", "b"}
    assert forte.seeds_engaged == {"a", "b"}
    assert forte.origin == "engajamento+intersecao"
    assert cands["outro"].origin == "intersecao"


def test_upsert_nao_duplica_nem_regride_etapa():
    st = Storage(":memory:")
    run = st.start_run("p", "x", "mock", 1, {})
    cands = list(build_candidates(["s"], {}, {"s": ["a", "b", "A"]}).values())
    assert st.upsert_candidates("p", "mock", cands, run) == (2, 0)
    st.conn.execute("UPDATE leads SET etapa='enriquecido' WHERE username='a'")
    assert st.upsert_candidates("p", "mock", cands, run) == (0, 2)
    rows = st.conn.execute("SELECT username, etapa FROM leads ORDER BY username").fetchall()
    assert [(r["username"], r["etapa"]) for r in rows] == [("a", "enriquecido"), ("b", "coletado")]


def test_duas_execucoes_nao_duplicam_nem_reenriquecem(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    db = Storage(tmp_path / "motor.db")
    first, _ = run_pipeline(tiny_persona, mock(tiny_fixtures), db=db)
    total = db.conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
    assert total == 7  # forte, medio, fraco, privado, sumiu, planilha, quebrado

    adapter = mock(tiny_fixtures)
    second, _ = run_pipeline(tiny_persona, adapter, db=db)
    assert second.status == "concluida"
    assert second.stats["candidatos_novos"] == 0
    assert second.stats["enriquecidos"] == 0          # nada volta para a fonte
    assert tuple(db.conn.execute("SELECT COUNT(*), COUNT(DISTINCT chave) FROM leads").fetchone()) == (7, 7)
    assert [r["username"] for r in second.records] == [r["username"] for r in first.records]


def test_mesma_pessoa_em_personas_diferentes_sao_leads_diferentes():
    st = Storage(":memory:")
    run = st.start_run("p1", "x", "mock", 1, {})
    cands = list(build_candidates(["s"], {}, {"s": ["a"]}).values())
    st.upsert_candidates("p1", "mock", cands, run)
    st.upsert_candidates("p2", "mock", cands, run)
    assert st.conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 2


def test_esquecer_titular_apaga_de_todas_as_personas():
    st = Storage(":memory:")
    run = st.start_run("p1", "x", "mock", 1, {})
    cands = list(build_candidates(["s"], {}, {"s": ["a", "b"]}).values())
    st.upsert_candidates("p1", "mock", cands, run)
    st.upsert_candidates("p2", "mock", cands, run)
    assert st.forget("@A") == 2
    assert st.conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 2
