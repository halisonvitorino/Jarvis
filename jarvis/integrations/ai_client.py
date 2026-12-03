"""Classe base e tipos para clientes de provedores de IA."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from typing import Any


class AIClientError(RuntimeError):
    """Exceção base para erros de clientes de provedores de IA."""


class NonRetryableError(AIClientError):
    """Erros que não devem disparar retry (ex: quota excedida, auth inválido)."""


def iter_sse_payloads(lines: Iterable[bytes | str]) -> Iterator[dict[str, Any]]:
    """Converte as linhas de um stream SSE em objetos JSON já decodificados.

    Linhas que não são ``data:``, vazias, ``[DONE]`` ou JSON inválido são
    ignoradas — provedores variam no ruído do stream.
    """
    for raw_line in lines:
        line = (
            raw_line.decode("utf-8", errors="replace")
            if isinstance(raw_line, bytes)
            else str(raw_line)
        ).strip()
        if not line.startswith("data:"):
            continue
        data = line[len("data:") :].strip()
        if not data or data == "[DONE]":
            continue
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            yield payload


def openai_sse_delta(payload: dict[str, Any]) -> str:
    """Extrai o delta de texto de um chunk no formato OpenAI (NVIDIA/Omniroute)."""
    try:
        content = payload["choices"][0]["delta"].get("content")
    except (KeyError, IndexError, TypeError, AttributeError):
        return ""
    return content if isinstance(content, str) else ""


class AIClient(ABC):
    """Interface abstrata para clientes de provedores de IA.

    Todo cliente de provedor (Gemini, NVIDIA, Omniroute, etc.) deve
    implementar esta interface para garantir consistência no sistema.
    """

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
    ) -> str:
        """Gera uma resposta de IA para o prompt fornecido.

        Args:
            prompt: Mensagem do usuário.
            system_prompt: Instrução do sistema (personalidade do assistente).
            model: Nome do modelo a ser usado (opcional, depende do provedor).
            temperature: Criatividade da resposta (0.0 a 2.0).
            top_p: Amostragem de núcleo (0.0 a 1.0).
            max_tokens: Número máximo de tokens gerados.

        Returns:
            Texto da resposta gerada.

        Raises:
            AIClientError: Se a solicitação falhar.
        """
        ...

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = 2048,
    ) -> Iterator[str]:
        """Gera a resposta em deltas de texto (C-006).

        Implementação padrão para provedores sem streaming: delega para
        ``generate`` e entrega a resposta inteira em um único delta. Assim o
        cérebro não precisa de caso especial para provedores sem SSE.
        """
        yield self.generate(
            prompt,
            system_prompt=system_prompt,
            model=model,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
        )

    @abstractmethod
    def is_available(self) -> bool:
        """Verifica se o provedor de IA está disponível para conexão."""

    @abstractmethod
    def health_check(self) -> dict:
        """Realiza uma verificação de saúde do provedor, retornando status e metadados.

        Returns:
            Dicionário com informações de saúde do provedor.
        """