"""Carrega e valida a definição de persona (YAML)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

SIGNALS = ("palavras_bio", "palavras_posts", "engajamento", "intersecao_sementes", "categoria")

DEFAULT_SATURATION = {
    "palavras_bio": 3,
    "palavras_posts": 6,
    "engajamento": 3,
    "intersecao_sementes": 3,
    "categoria": 1,
}


class PersonaError(ValueError):
    """Persona inválida. A mensagem diz o campo e o que corrigir."""


@dataclass(frozen=True)
class Persona:
    slug: str
    nome: str
    descricao: str
    palavras_chave: tuple[str, ...]
    sementes: tuple[str, ...]
    pesos: dict[str, float]
    saturacao: dict[str, float]
    score_minimo: float
    categorias_alvo: tuple[str, ...] = ()
    remover_privados: bool = True
    remover_desativados: bool = True
    coletar_contato: bool = True
    posts_por_perfil: int = 12
    seguidores_por_semente: int = 1000
    engajadores_por_semente: int = 500
    fingerprint: str = field(default="", compare=False)


def normalize(text: str | None) -> str:
    """minúsculas, sem acento, '#' e '@' viram espaço."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[#@]", " ", text.lower())


def _require(data: dict, key: str, kind: type | tuple[type, ...]):
    if key not in data or data[key] in (None, "", [], {}):
        raise PersonaError(f"campo obrigatório ausente: '{key}'")
    if not isinstance(data[key], kind):
        raise PersonaError(f"campo '{key}' tem tipo errado (esperado {kind})")
    return data[key]


def load_persona(path: str | Path) -> Persona:
    path = Path(path)
    if not path.exists():
        raise PersonaError(f"arquivo de persona não encontrado: {path}")
    raw_text = path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(raw_text) or {}
    except yaml.YAMLError as exc:
        raise PersonaError(f"YAML inválido em {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PersonaError("a persona precisa ser um mapa YAML (chave: valor)")

    nome = str(_require(data, "nome", str)).strip()
    palavras = [str(p).strip() for p in _require(data, "palavras_chave", list) if str(p).strip()]
    sementes = [str(s).strip().lstrip("@") for s in _require(data, "sementes", list) if str(s).strip()]
    pesos_raw = _require(data, "pesos", dict)

    unknown = set(pesos_raw) - set(SIGNALS)
    if unknown:
        raise PersonaError(f"sinal desconhecido em 'pesos': {', '.join(sorted(unknown))}. Válidos: {', '.join(SIGNALS)}")
    pesos = {s: float(pesos_raw.get(s, 0) or 0) for s in SIGNALS}
    if any(v < 0 for v in pesos.values()) or sum(pesos.values()) <= 0:
        raise PersonaError("'pesos' precisa de valores >= 0 e soma maior que zero")

    sat_raw = data.get("saturacao") or {}
    saturacao = {s: float(sat_raw.get(s, DEFAULT_SATURATION[s])) for s in SIGNALS}
    if any(v <= 0 for v in saturacao.values()):
        raise PersonaError("'saturacao' precisa de valores maiores que zero")

    score_minimo = float(data.get("score_minimo", 0))
    if not 0 <= score_minimo <= 100:
        raise PersonaError("'score_minimo' precisa estar entre 0 e 100")

    filtro = data.get("filtro") or {}
    privacidade = data.get("privacidade") or {}
    coleta = data.get("coleta") or {}

    slug = data.get("id") or path.stem
    slug = re.sub(r"[^a-z0-9_-]+", "_", normalize(str(slug))).strip("_") or "persona"

    return Persona(
        slug=slug,
        nome=nome,
        descricao=str(data.get("descricao", "")).strip(),
        palavras_chave=tuple(dict.fromkeys(palavras)),
        sementes=tuple(dict.fromkeys(sementes)),
        pesos=pesos,
        saturacao=saturacao,
        score_minimo=score_minimo,
        categorias_alvo=tuple(str(c) for c in data.get("categorias_alvo") or ()),
        remover_privados=bool(filtro.get("remover_privados", True)),
        remover_desativados=bool(filtro.get("remover_desativados", True)),
        coletar_contato=bool(privacidade.get("coletar_contato", True)),
        posts_por_perfil=int(coleta.get("posts_por_perfil", 12)),
        seguidores_por_semente=int(coleta.get("seguidores_por_semente", 1000)),
        engajadores_por_semente=int(coleta.get("engajadores_por_semente", 500)),
        fingerprint=hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:12],
    )
