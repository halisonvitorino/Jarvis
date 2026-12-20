"""Cliente para integração com a API da OpenAI (formato /chat/completions)."""
from __future__ import annotations

import base64
import json
import os
from typing import Any

import urllib.error
import urllib.request

from jarvis.integrations.ai_client import (
    AIClient,
    AIClientError,
    NonRetryableError,
    describe_http_failure,
    is_non_retryable_status,
    iter_sse_payloads,
    openai_sse_delta,
)

MAX_RESPONSE_BYTES = 1024 * 1024  # 1 MiB máximo
MAX_GENERATED_TOKENS = 16384


class OpenAIError(AIClientError):
    """Indica falha ao solicitar uma resposta à API da OpenAI."""


class OpenAIClient(AIClient):
    """Cliente para interagir com a API da OpenAI (/chat/completions)."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.api_key = (
            api_key
            or os.getenv("JARVIS_OPENAI_API_KEY", "")
            or os.getenv("OPENAI_API_KEY", "")
        )
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.model = model or "gpt-4o-mini"
        #: Prazo de cada requisição, configurável por ``Settings`` (B-03).
        self.timeout = float(timeout)

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = MAX_GENERATED_TOKENS,
    ) -> str:
        """Gera uma resposta usando a API da OpenAI.

        Raises:
            OpenAIError: Se a solicitação falhar.
        """
        if not self.api_key:
            raise OpenAIError(
                "Chave API da OpenAI não configurada. "
                "Defina a variável de ambiente OPENAI_API_KEY ou "
                "configure JARVIS_OPENAI_API_KEY no .env"
            )

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": False,
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            req = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
                if len(response_bytes) > MAX_RESPONSE_BYTES:
                    raise OpenAIError(
                        "A resposta da OpenAI excede o limite permitido."
                    )
                body = json.loads(response_bytes.decode("utf-8"))
        except urllib.error.HTTPError as e:
            self._raise_http_error(e)
        except urllib.error.URLError as e:
            raise OpenAIError(f"Erro de conexão à OpenAI: {e}") from e
        except Exception as e:
            raise OpenAIError(f"Erro inesperado ao chamar OpenAI: {e}") from e

        if not isinstance(body, dict):
            raise OpenAIError("A OpenAI retornou uma resposta inválida.")

        try:
            text = body.get("choices", [{}])[0].get("message", {}).get("content", "")
        except (AttributeError, IndexError, KeyError):
            raise OpenAIError("A OpenAI retornou uma resposta inválida.")

        if not isinstance(text, str) or not text.strip():
            raise OpenAIError("A OpenAI retornou uma resposta vazia.")
        return text.strip()

    def generate_with_image(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = MAX_GENERATED_TOKENS,
    ) -> str:
        """Gera uma resposta com texto e imagem (formato OpenAI multimodal)."""
        if not self.api_key:
            raise OpenAIError(
                "Chave API da OpenAI não configurada. "
                "Configure JARVIS_OPENAI_API_KEY no .env"
            )

        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": (
                                f"data:{mime_type};base64,"
                                + base64.b64encode(image_bytes).decode("ascii")
                            )
                        },
                    },
                ],
            }
        )

        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": False,
        }

        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
                if len(response_bytes) > MAX_RESPONSE_BYTES:
                    raise OpenAIError(
                        "A resposta da OpenAI excede o limite permitido."
                    )
                body = json.loads(response_bytes.decode("utf-8"))
        except urllib.error.HTTPError as e:
            self._raise_http_error(e)
        except urllib.error.URLError as e:
            raise OpenAIError(f"Erro de conexão à OpenAI: {e}") from e

        try:
            text = body.get("choices", [{}])[0].get("message", {}).get("content", "")
        except (AttributeError, IndexError, KeyError):
            raise OpenAIError("A OpenAI retornou uma resposta inválida.")

        if not isinstance(text, str) or not text.strip():
            raise OpenAIError("A OpenAI retornou uma resposta vazia.")
        return text.strip()

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = MAX_GENERATED_TOKENS,
    ):
        """Transmite a resposta da OpenAI em deltas via SSE (C-006)."""
        if not self.api_key:
            raise OpenAIError(
                "Chave API da OpenAI não configurada. "
                "Configure JARVIS_OPENAI_API_KEY no .env"
            )

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": True,
        }

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                for chunk in iter_sse_payloads(response):
                    delta = openai_sse_delta(chunk)
                    if delta:
                        yield delta
        except urllib.error.HTTPError as e:
            self._raise_http_error(e)
        except urllib.error.URLError as e:
            raise OpenAIError(f"Erro de conexão à OpenAI: {e}") from e

    @staticmethod
    def _raise_http_error(exc: urllib.error.HTTPError) -> None:
        """Classifica o erro HTTP da OpenAI (B-03)."""
        if is_non_retryable_status(exc.code):
            raise NonRetryableError(
                f"A OpenAI recusou a solicitação (HTTP {exc.code})."
            ) from exc
        raise OpenAIError(describe_http_failure("OpenAI", exc.code)) from exc

    def is_available(self) -> bool:
        """Verifica se a chave API da OpenAI está configurada."""
        return bool(self.api_key)

    def health_check(self) -> dict:
        """Realiza uma verificação de saúde simples da OpenAI."""
        if not self.is_available():
            return {"available": False, "reason": "API key not configured"}
        return {
            "available": True,
            "model": self.model,
            "api_key_configured": True,
        }
