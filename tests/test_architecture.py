"""Regra de arquitetura: só motor/adapters/ conhece a fonte concreta."""

import ast
from pathlib import Path

from tests.conftest import ROOT


def test_nenhum_modulo_fora_de_adapters_importa_um_provedor_concreto():
    offenders = []
    for path in (ROOT / "motor").rglob("*.py"):
        if "adapters" in path.relative_to(ROOT / "motor").parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any("mock" in n for n in names):
                offenders.append(str(path.relative_to(ROOT)))
        if "mock" in path.read_text(encoding="utf-8").lower():
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_docs_do_adaptador_nao_citam_fonte_especifica():
    text = (ROOT / "docs" / "ADAPTER.md").read_text(encoding="utf-8").lower()
    for name in ("instagram", "tiktok", "twitter", "facebook", "linkedin", "youtube", "threads", "kwai"):
        assert name not in text, name
