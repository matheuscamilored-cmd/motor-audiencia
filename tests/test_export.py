"""Exportação: CSV e JSON válidos, ordenados e seguros."""

import csv
import json

from motor.pipeline.export import COLUMNS, _csv_safe
from motor.storage import Storage
from tests.conftest import mock


def _files(tmp_path):
    out = tmp_path / "saida"
    return sorted(out.glob("*.csv")), sorted(out.glob("*.json"))


def test_csv_e_json_validos_e_ordenados(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    result, _ = run_pipeline(tiny_persona, mock(tiny_fixtures), db=Storage(tmp_path / "m.db"), min_score=0)
    assert result.status == "concluida"
    (csv_path,), (json_path,) = _files(tmp_path)

    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == COLUMNS
        rows = list(reader)
    scores = [float(r["score"]) for r in rows]
    assert scores == sorted(scores, reverse=True)

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["total"] == len(payload["leads"]) == len(rows)
    assert [lead["username"] for lead in payload["leads"]] == [r["username"] for r in rows]
    top = payload["leads"][0]
    assert top["username"] == "forte"
    assert isinstance(top["score"], float) and isinstance(top["seguidores"], int)
    assert isinstance(top["sinais"], dict) and top["sinais"]["jungle"] == 2
    assert top["email_publico"] == "forte@example.com"
    assert top["origem"] == "engajamento+intersecao"
    assert top["data_coleta"]
    # privados e desativados saem por padrão
    assert {"privado", "sumiu"}.isdisjoint(r["username"] for r in rows)


def test_csv_neutraliza_formula_mas_preserva_telefone(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    run_pipeline(tiny_persona, mock(tiny_fixtures), db=Storage(tmp_path / "m.db"), min_score=0)
    (csv_path,), _ = _files(tmp_path)
    rows = {r["username"]: r for r in csv.DictReader(csv_path.open(encoding="utf-8-sig", newline=""))}
    assert rows["planilha"]["bio"].startswith("'=HYPERLINK")
    assert rows["forte"]["telefone_publico"] == "+55 00 91234-5678"
    assert _csv_safe("-1+2") == "'-1+2" and _csv_safe("@cmd") == "'@cmd"
    assert _csv_safe(True) == "sim" and _csv_safe(None) == ""


def test_exportar_so_csv_ou_so_json(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    from motor.pipeline.export import export_leads
    from motor.persona import load_persona

    db = Storage(tmp_path / "m.db")
    run_pipeline(tiny_persona, mock(tiny_fixtures), db=db)
    persona = load_persona(tiny_persona)
    only_csv = export_leads(db.approved("teste"), persona, "csv", tmp_path / "x", 40, stamp="t")
    only_json = export_leads(db.approved("teste"), persona, "json", tmp_path / "y", 40, stamp="t")
    assert [p.suffix for p in only_csv] == [".csv"] and [p.suffix for p in only_json] == [".json"]


def test_dry_run_nao_grava_arquivos(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    result, _ = run_pipeline(tiny_persona, mock(tiny_fixtures), dry_run=True)
    assert result.status == "concluida" and result.records and result.paths == []
    assert not (tmp_path / "saida").exists()


def test_privacidade_sem_contato_nao_grava_email(run_pipeline, tiny_fixtures, tiny_persona, tmp_path):
    no_contact = tmp_path / "sem_contato.yaml"
    no_contact.write_text(tiny_persona.read_text() + "privacidade: {coletar_contato: false}\n")
    result, storage = run_pipeline(no_contact, mock(tiny_fixtures), dry_run=True)
    assert result.records
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM leads WHERE email_publico IS NOT NULL OR telefone_publico IS NOT NULL").fetchone()[0] == 0
