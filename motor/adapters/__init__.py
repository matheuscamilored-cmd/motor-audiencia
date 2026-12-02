"""Registro de adaptadores.

O resto do motor pede um adaptador pelo nome (`create_adapter("mock")`) e
recebe um SourceAdapter. Para plugar uma fonte real, registre-a aqui ou
passe o caminho completo `pacote.modulo:Classe` em `--fonte`.
"""

from __future__ import annotations

import importlib

from .base import (
    AdapterError,
    Engagement,
    Pacing,
    Post,
    ProfileNotFoundError,
    PublicProfile,
    RateLimitedError,
    SourceAdapter,
    TransientError,
    VerificationRequiredError,
)

#: fonte usada quando --fonte não é informado
DEFAULT_SOURCE = "mock"

# nome curto -> "modulo:Classe"
REGISTRY: dict[str, str] = {
    "mock": "motor.adapters.mock:MockAdapter",
}


def create_adapter(name: str, **options) -> SourceAdapter:
    """Instancia o adaptador `name` com `options` (vindas de --fonte-opt)."""
    target = REGISTRY.get(name, name)
    if ":" not in target:
        raise ValueError(
            f"Fonte desconhecida: {name!r}. Disponíveis: {', '.join(sorted(REGISTRY))} "
            "ou use 'pacote.modulo:Classe'."
        )
    module_name, class_name = target.split(":", 1)
    cls = getattr(importlib.import_module(module_name), class_name)
    adapter = cls(**options)
    if not isinstance(adapter, SourceAdapter):
        raise TypeError(f"{target} não implementa SourceAdapter")
    return adapter


__all__ = [
    "AdapterError",
    "Engagement",
    "Pacing",
    "Post",
    "ProfileNotFoundError",
    "PublicProfile",
    "RateLimitedError",
    "SourceAdapter",
    "TransientError",
    "VerificationRequiredError",
    "DEFAULT_SOURCE",
    "REGISTRY",
    "create_adapter",
]
