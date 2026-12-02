"""Critérios de aceite pela linha de comando."""

import json
import os
import subprocess
import sys

from motor.cli import main
from tests.conftest import EXAMPLE_PERSONA, ROOT


def test_dry_run_do_criterio_de_aceite(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    code = main(["--persona", str(EXAMPLE_PERSONA), "--dry-run", "--texto"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Sementes" in out and "aprovados" in out
    assert not (tmp_path / "data").exists() and not (tmp_path / "saida").exists()


def test_execucao_completa_grava_banco_e_arquivos(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    code = main(["--persona", str(EXAMPLE_PERSONA), "--texto", "--min-score", "60", "--max-seeds", "2",
                 "--limit", "40", "--export", "json"])
    assert code == 0
    files = list((tmp_path / "saida").glob("*.json"))
    assert len(files) == 1 and not list((tmp_path / "saida").glob("*.csv"))
    leads = json.loads(files[0].read_text(encoding="utf-8"))["leads"]
    assert leads and all(lead["score"] >= 60 for lead in leads)
    assert (tmp_path / "data" / "motor.db").exists()
    assert not (tmp_path / "data" / "motor.lock").exists()   # lock liberado
    assert list((tmp_path / "logs").glob("motor_*.log"))


def test_entrada_invalida_sai_com_codigo_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["--dry-run"]) == 2
    assert main(["--persona", "nao_existe.yaml", "--dry-run"]) == 2
    assert main(["--persona", str(EXAMPLE_PERSONA), "--min-score", "150", "--dry-run"]) == 2
    assert main(["--persona", str(EXAMPLE_PERSONA), "--fonte", "inexistente", "--dry-run"]) == 2


def test_run_py_como_processo(tmp_path):
    """O comando exato do aceite, num processo separado."""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    proc = subprocess.run([sys.executable, str(ROOT / "run.py"), "--persona", str(EXAMPLE_PERSONA), "--dry-run",
                           "--texto"], cwd=tmp_path, capture_output=True, text=True, env=env, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "Pronto" in proc.stdout or "Resultado" in proc.stdout
