"""Contrato de um adaptador de fonte (SourceAdapter).

Este é o ÚNICO ponto de contato entre o motor e a fonte de perfis públicos.
Nenhum módulo fora de `motor/adapters/` conhece a fonte real: ele só fala
com objetos que cumprem esta interface e só vê os tipos definidos aqui.

O contrato completo (semântica, erros, ritmo) está em docs/ADAPTER.md.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Iterator, Literal

# --------------------------------------------------------------------------- #
# Tipos de dados que o adaptador devolve
# --------------------------------------------------------------------------- #

AccountStatus = Literal["ativa", "privada", "desativada"]


@dataclass(frozen=True)
class PublicProfile:
    """Todos os campos publicamente visíveis de um perfil.

    Campo ausente na fonte = None (nunca string vazia inventada).
    """

    username: str
    display_name: str | None = None
    bio: str | None = None
    followers: int | None = None
    following: int | None = None
    posts_count: int | None = None
    is_private: bool = False
    is_verified: bool = False
    category: str | None = None
    external_url: str | None = None
    public_email: str | None = None
    public_phone: str | None = None
    status: AccountStatus = "ativa"


@dataclass(frozen=True)
class Post:
    """Uma publicação pública recente de um perfil."""

    post_id: str
    caption: str = ""
    likes: int | None = None
    comments: int | None = None


@dataclass(frozen=True)
class Engagement:
    """Um usuário que interagiu publicamente com uma publicação da semente."""

    username: str
    kind: Literal["curtida", "comentario"]
    post_id: str
    text: str = ""


@dataclass(frozen=True)
class Pacing:
    """Ritmo recomendado pelo adaptador entre chamadas (segundos).

    O motor sorteia um atraso uniforme em [min_delay, max_delay] antes de
    cada chamada. Serve para respeitar o limite de uso da fonte.
    """

    min_delay: float = 1.0
    max_delay: float = 3.0


# --------------------------------------------------------------------------- #
# Erros que o adaptador DEVE usar (o motor decide o que fazer com cada um)
# --------------------------------------------------------------------------- #


class AdapterError(Exception):
    """Erro genérico da fonte. O item falha, o lote continua."""


class TransientError(AdapterError):
    """Falha passageira (queda de conexão, timeout, 5xx). O motor repete com backoff."""


class RateLimitedError(TransientError):
    """A fonte pediu para desacelerar. `retry_after` em segundos, se a fonte informar."""

    def __init__(self, message: str = "limite de uso atingido", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class VerificationRequiredError(AdapterError):
    """A fonte exigiu verificação humana (desafio, confirmação de conta).

    O motor NÃO tenta contornar: ele salva o checkpoint, encerra a execução
    como interrompida e pede que a pessoa resolva antes de retomar.
    """


class ProfileNotFoundError(AdapterError):
    """O perfil não existe mais ou foi desativado. Não é repetido."""


# --------------------------------------------------------------------------- #
# A interface
# --------------------------------------------------------------------------- #


class SourceAdapter(ABC):
    """Interface que todo provedor de perfis públicos implementa."""

    #: identificador curto e estável do provedor (vai para a chave de dedupe)
    name: str = "abstrato"

    @property
    def pacing(self) -> Pacing:
        """Ritmo recomendado entre chamadas. Sobrescreva no adaptador real."""
        return Pacing()

    @abstractmethod
    def get_profile(self, username: str) -> PublicProfile:
        """Devolve todos os campos públicos do perfil.

        Levanta ProfileNotFoundError se não existir/desativado,
        RateLimitedError, TransientError ou VerificationRequiredError.
        """

    @abstractmethod
    def get_recent_posts(self, username: str, limit: int = 12) -> list[Post]:
        """Publicações públicas recentes. Perfil privado → lista vazia."""

    @abstractmethod
    def iter_engagers(self, username: str, max_posts: int = 12, limit: int = 500) -> Iterator[Engagement]:
        """Quem curtiu/comentou publicamente as publicações recentes da semente."""

    @abstractmethod
    def iter_followers(self, username: str, limit: int = 1000) -> Iterator[str]:
        """Usernames de seguidores públicos da semente (até `limit`)."""

    def close(self) -> None:  # pragma: no cover - opcional
        """Libera recursos (sessões, arquivos). Opcional."""
