"""Provedor simulado: lê fixtures JSON locais. Zero rede.

Opções (via `--fonte-opt chave=valor`):
    fixtures      pasta com perfis.json e grafo.json (padrão: fixtures/mock)
    taxa_falha    probabilidade de queda de conexão por chamada (0..1)
    taxa_limite   probabilidade de "limite de uso" por chamada (0..1)
    semente       semente do sorteio de falhas (reprodutível)
    verificacao_apos  exige "verificação" depois de N chamadas (testa a parada)
    falhar        usernames separados por vírgula que sempre falham

Além disso, cada perfil da fixture pode ter `"_falha"`:
    "transitoria_1x"  falha na 1ª chamada e funciona na 2ª
    "permanente"      falha sempre (erro genérico)
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Iterator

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

DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "mock"

_PROFILE_FIELDS = (
    "display_name", "bio", "followers", "following", "posts_count", "is_private",
    "is_verified", "category", "external_url", "public_email", "public_phone", "status",
)


def _as_float(value, default: float = 0.0) -> float:
    return default if value in (None, "") else float(value)


class MockAdapter(SourceAdapter):
    name = "mock"

    def __init__(
        self,
        fixtures: str | Path | None = None,
        taxa_falha: float | str = 0.0,
        taxa_limite: float | str = 0.0,
        semente: int | str = 42,
        verificacao_apos: int | str | None = None,
        falhar: str | list[str] | None = None,
        atraso_min: float | str = 0.0,
        atraso_max: float | str = 0.01,
    ) -> None:
        base = Path(fixtures) if fixtures else DEFAULT_FIXTURES
        perfis = json.loads((base / "perfis.json").read_text(encoding="utf-8"))
        grafo = json.loads((base / "grafo.json").read_text(encoding="utf-8"))
        self._profiles: dict[str, dict] = {p["username"].lower(): p for p in perfis["perfis"]}
        self._followers: dict[str, list[str]] = grafo.get("seguidores", {})
        self._engagement: dict[str, list[dict]] = grafo.get("engajamento", {})

        self._fail_rate = _as_float(taxa_falha)
        self._limit_rate = _as_float(taxa_limite)
        self._rng = random.Random(int(semente))
        self._verify_after = int(verificacao_apos) if verificacao_apos not in (None, "") else None
        if isinstance(falhar, str):
            falhar = [u.strip() for u in falhar.split(",") if u.strip()]
        self._always_fail = {u.lower() for u in (falhar or [])}
        self._pacing = Pacing(_as_float(atraso_min), _as_float(atraso_max, 0.01))

        self.calls = 0  # contador público, útil em testes
        self._seen_once: set[str] = set()

    # ------------------------------------------------------------------ util
    @property
    def pacing(self) -> Pacing:
        return self._pacing

    def _tick(self, key: str) -> None:
        """Simula o comportamento hostil de uma fonte real."""
        self.calls += 1
        if self._verify_after is not None and self.calls > self._verify_after:
            raise VerificationRequiredError("a fonte pediu verificação humana (simulado)")
        if key in self._always_fail:
            raise AdapterError(f"falha permanente simulada para @{key}")
        if self._limit_rate and self._rng.random() < self._limit_rate:
            raise RateLimitedError("limite de uso (simulado)", retry_after=0.01)
        if self._fail_rate and self._rng.random() < self._fail_rate:
            raise TransientError("queda de conexão (simulada)")

    def _raw(self, username: str) -> dict:
        raw = self._profiles.get(username.lower())
        if raw is None:
            raise ProfileNotFoundError(f"@{username} não encontrado")
        return raw

    def _fixture_failure(self, raw: dict, scope: str) -> None:
        mode = raw.get("_falha")
        key = f"{scope}:{raw['username'].lower()}"
        if mode == "permanente":
            raise AdapterError(f"falha permanente simulada para @{raw['username']}")
        if mode == "transitoria_1x" and key not in self._seen_once:
            self._seen_once.add(key)
            raise TransientError(f"queda de conexão simulada em @{raw['username']}")

    # -------------------------------------------------------------- contrato
    def get_profile(self, username: str) -> PublicProfile:
        self._tick(username.lower())
        raw = self._raw(username)
        self._fixture_failure(raw, "perfil")
        if raw.get("status") == "desativada":
            raise ProfileNotFoundError(f"@{username} desativado")
        data = {k: raw.get(k) for k in _PROFILE_FIELDS if k in raw}
        data.setdefault("status", "privada" if raw.get("is_private") else "ativa")
        return PublicProfile(username=raw["username"], **data)

    def get_recent_posts(self, username: str, limit: int = 12) -> list[Post]:
        self._tick(username.lower())
        raw = self._raw(username)
        if raw.get("is_private") or raw.get("status") == "desativada":
            return []
        return [Post(**p) for p in raw.get("posts", [])[:limit]]

    def iter_engagers(self, username: str, max_posts: int = 12, limit: int = 500) -> Iterator[Engagement]:
        self._tick(username.lower())
        for i, item in enumerate(self._engagement.get(username.lower(), [])):
            if i >= limit:
                return
            yield Engagement(**item)

    def iter_followers(self, username: str, limit: int = 1000) -> Iterator[str]:
        self._tick(username.lower())
        for i, follower in enumerate(self._followers.get(username.lower(), [])):
            if i >= limit:
                return
            yield follower
