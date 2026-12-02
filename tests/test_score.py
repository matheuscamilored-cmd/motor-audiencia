"""Score correto por persona."""

import pytest

from motor.persona import PersonaError, load_persona
from motor.pipeline import keyword_hits, score_lead
from tests.conftest import EXAMPLE_PERSONA, mock


def test_keyword_hits_normaliza_e_respeita_palavra_inteira():
    kws = ["lol", "league of legends", "ranqueada", "elo", "main"]
    hits = keyword_hits("#LoL e LEAGUE   OF Legends na RANQUEADA; elogio e maintenance não contam", kws)
    assert hits == {"lol": 1, "league of legends": 1, "ranqueada": 1}


def test_keyword_hits_conta_repeticoes_e_ignora_acento():
    assert keyword_hits("rânqueada ranqueada RANQUEADA", ["ranqueada"]) == {"ranqueada": 3}
    assert keyword_hits(None, ["lol"]) == {}


def test_score_calculado_a_mao(tiny_persona):
    persona = load_persona(tiny_persona)
    lead = {
        "nome_exibido": "Forte",
        "bio": "main jungle | elo ouro",                 # 3 termos distintos -> 3/3 x 30 = 30
        "legendas": ["build nova", "duo?"],               # 2 ocorrências   -> 2/6 x 20 = 6,667
        "engajamentos": 1,                                # 1/3 x 20        = 6,667
        "sementes_seguidas": ["semente_a", "semente_b"],  # 2/3 x 20        = 13,333
        "categoria": "gamer",                             # na lista, sem caixa -> 10
    }
    result = score_lead(persona, lead)
    assert result.score == pytest.approx(66.7)
    assert result.signals == {"build": 1, "duo": 1, "elo": 1, "jungle": 1, "main": 1}
    assert result.components["palavras_bio"] == 1.0


def test_score_limites_zero_e_cem(tiny_persona):
    persona = load_persona(tiny_persona)
    assert score_lead(persona, {"bio": "receitas", "legendas": "[]", "sementes_seguidas": "[]"}).score == 0
    full = {"bio": "lol elo main", "legendas": ["lol"] * 10, "engajamentos": 9,
            "sementes_seguidas": ["a", "b", "c"], "categoria": "Gamer"}
    assert score_lead(persona, full).score == 100


def test_pesos_da_persona_mudam_o_score(tmp_path, tiny_persona):
    text = tiny_persona.read_text().replace(
        "pesos: {palavras_bio: 30, palavras_posts: 20, engajamento: 20, intersecao_sementes: 20, categoria: 10}",
        "pesos: {palavras_bio: 0, palavras_posts: 0, engajamento: 0, intersecao_sementes: 0, categoria: 10}")
    only_cat = tmp_path / "so_categoria.yaml"
    only_cat.write_text(text)
    persona = load_persona(only_cat)
    assert score_lead(persona, {"bio": "lol elo main", "categoria": "Gamer"}).score == 100
    assert score_lead(persona, {"bio": "lol elo main", "categoria": "Culinária"}).score == 0


def test_persona_invalida_explica_o_campo(tmp_path):
    bad = tmp_path / "ruim.yaml"
    bad.write_text("nome: x\npalavras_chave: [a]\nsementes: [s]\npesos: {seguidores: 10}\n")
    with pytest.raises(PersonaError, match="sinal desconhecido"):
        load_persona(bad)
    bad.write_text("nome: x\nsementes: [s]\npesos: {categoria: 1}\n")
    with pytest.raises(PersonaError, match="palavras_chave"):
        load_persona(bad)


def test_persona_exemplo_separa_gamers_de_outros_publicos(run_pipeline):
    """Com as fixtures realistas: aprovados têm sinais; nenhum aprovado abaixo do corte."""
    result, storage = run_pipeline(EXAMPLE_PERSONA, mock(), dry_run=True)
    assert result.status == "concluida"
    assert len(result.records) >= 30
    assert all(r["score"] >= 40 and r["sinais"] for r in result.records)
    scores = [r["score"] for r in result.records]
    assert scores == sorted(scores, reverse=True)
    discarded = storage.conn.execute(
        "SELECT AVG(score) FROM leads WHERE status='descartado' AND status_conta='ativa'").fetchone()[0]
    assert sum(scores) / len(scores) > discarded + 20
