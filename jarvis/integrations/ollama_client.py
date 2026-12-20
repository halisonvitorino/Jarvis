from __future__ import annotations

import base64
import json
import os
import urllib.error as error
import urllib.request as request
from typing import Any

from jarvis.integrations.ai_client import (
    AIClient,
    AIClientError,
    NonRetryableError,
    describe_http_failure,
    is_non_retryable_status,
    iter_sse_payloads,
    openai_sse_delta,
)

MAX_RESPONSE_BYTES = 1024 * 1024
MAX_GENERATED_TOKENS = 2048


class OllamaError(AIClientError):
    """Indica falha ao solicitar uma resposta ao Ollama local."""


class OllamaClient(AIClient):
    """Cliente para interagir com o Ollama local (execução de modelos locais).

    Este cliente é distinto do OmnirouteClient e possui implementação
    e configuração próprias, conforme especificado no AUDITORIA.md.
    """

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        self.model = model or "llama3.2"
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
        """Gera uma resposta usando o Ollama local.

        Args:
            prompt: Mensagem do usuário.
            system_prompt: Prompt do sistema (personalidade do assistente).
            model: Nome do modelo Ollama (ex: llama3.2, mistral).
            temperature: Criatividade da resposta (0.0 a 2.0).
            top_p: Amostragem de núcleo (0.0 a 1.0).
            max_tokens: Número máximo de tokens gerados.

        Returns:
            Texto da resposta gerada.

        Raises:
            OllamaError: Se a solicitação falhar.
        """
        if model is None:
            model = self.model

        # Ollama API /api/generate
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "system": system_prompt or "",
            "stream": False,
            "think": False,
            "options": {
                "temperature": temperature,
                "top_p": top_p,
                "num_predict": max_tokens,
            },
        }

        body = self._post_generate(payload)

        if not isinstance(body, dict):
            raise OllamaError("O Ollama retornou uma resposta inválida.")

        text = body.get("response", "")
        if not isinstance(text, str) or not text.strip():
            raise OllamaError("O Ollama retornou uma resposta vazia.")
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
        """Gera uma resposta com texto e imagem (D-007).

        A imagem vai no campo ``images`` da API ``/api/generate``, em base64.

        Raises:
            OllamaError: Se a solicitação falhar.
        """
        payload: dict[str, Any] = {
            "model": model or self.model,
            "prompt": prompt,
            "system": system_prompt or "",
            "stream": False,
            "think": False,
            "images": [base64.b64encode(image_bytes).decode("ascii")],
            "options": {
                "temperature": temperature,
                "top_p": top_p,
                "num_predict": max_tokens,
            },
        }

        body = self._post_generate(payload)

        if not isinstance(body, dict):
            raise OllamaError("O Ollama retornou uma resposta inválida.")

        text = body.get("response", "")
        if not isinstance(text, str) or not text.strip():
            raise OllamaError("O Ollama retornou uma resposta vazia.")
        return text.strip()

    def _post_generate(self, payload: dict[str, Any]) -> Any:
        """Envia o payload a ``/api/generate`` e devolve o JSON.

        Desliga o modo de raciocínio (``think: false``) para modelos que o
        suportam, pois o raciocínio visível só atrasa respostas curtas. Se o
        modelo não suportar o campo (HTTP 400), repete o pedido sem ele.
        """
        headers = {"Content-Type": "application/json"}
        try:
            return self._send_generate(payload, headers)
        except error.HTTPError as exc:
            if exc.code != 400 or "think" not in payload:
                raise OllamaError("A solicitação ao Ollama falhou.") from exc
            retry_payload = {k: v for k, v in payload.items() if k != "think"}
            try:
                return self._send_generate(retry_payload, headers)
            except (error.URLError, OSError) as retry_exc:
                raise OllamaError("A solicitação ao Ollama falhou.") from retry_exc
        except (error.URLError, OSError) as exc:
            raise OllamaError("A solicitação ao Ollama falhou.") from exc

    def _send_generate(self, payload: dict[str, Any], headers: dict[str, str]) -> Any:
        req = request.Request(
            f"{self.base_url}/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with request.urlopen(req, timeout=self.timeout) as response:
            response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
            if len(response_bytes) > MAX_RESPONSE_BYTES:
                raise OllamaError("A resposta do Ollama excede o limite permitido.")
            return json.loads(response_bytes.decode("utf-8"))

    def is_available(self) -> bool:
        """Verifica se o servidor Ollama local está acessível."""
        try:
            req = request.Request(
                f"{self.base_url}/api/tags",
                headers={"Content-Type": "application/json"},
                method="GET",
            )
            with request.urlopen(req, timeout=5) as response:
                return response.status == 200
        except Exception:
            return False

    def health_check(self) -> dict:
        """Realiza uma verificação de saúde simples do Ollama."""
        try:
            available = self.is_available()
            return {
                "available": available,
                "model": self.model,
                "base_url": self.base_url,
                "reason": None if available else "Ollama server not reachable",
            }
        except Exception as exc:  # pylint: disable=broad-except
            return {"available": False, "reason": str(exc)}


class OmnirouteError(AIClientError):
    """Indica falha ao solicitar uma resposta ao serviço Omniroute."""


class OmnirouteClient(AIClient):
    """Cliente para interagir com o serviço Omniroute.

    Distinto do OllamaClient: o Omniroute é um serviço remoto de roteamento
    de modelos, enquanto o Ollama executa modelos localmente.
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.base_url = (base_url or "http://127.0.0.1:20128/v1").rstrip("/")
        self.api_key = api_key or os.getenv("OMNIROUTE_API_KEY", "")
        self.model = model or "default"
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
        """Gera uma resposta usando o serviço Omniroute.

        Args:
            prompt: Mensagem do usuário.
            system_prompt: Prompt do sistema (personalidade do assistente).
            model: Nome do modelo a ser usado.
            temperature: Criatividade da resposta (0.0 a 2.0).
            top_p: Amostragem de núcleo (0.0 a 1.0).
            max_tokens: Número máximo de tokens gerados.

        Returns:
            Texto da resposta gerada.

        Raises:
            OmnirouteError: Se a solicitação falhar.
        """
        if model is None:
            model = self.model or "default"

        # B-04: ``/chat/completions`` é compatível com OpenAI e espera
        # ``messages``, não ``prompt``/``system``.
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
        }

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            req = request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with request.urlopen(req, timeout=self.timeout) as response:
                response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
                if len(response_bytes) > MAX_RESPONSE_BYTES:
                    raise OmnirouteError("A resposta do Omniroute excede o limite permitido.")
                body = json.loads(response_bytes.decode("utf-8"))
        except error.HTTPError as exc:
            self._raise_http_error(exc)
        except (
            error.URLError,
            OSError,
        ) as exc:
            raise OmnirouteError("A solicitação ao Omniroute falhou.") from exc

        if not isinstance(body, dict):
            raise OmnirouteError("O Omniroute retornou uma resposta inválida.")

        text = body.get("choices", [{}])[0].get("message", {}).get("content")
        if not isinstance(text, str) or not text.strip():
            raise OmnirouteError("O Omniroute retornou uma resposta vazia.")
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
        """Transmite a resposta do Omniroute em deltas via SSE (C-006)."""
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": model or self.model or "default",
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": True,
        }

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                for chunk in iter_sse_payloads(response):
                    delta = openai_sse_delta(chunk)
                    if delta:
                        yield delta
        except error.HTTPError as exc:
            self._raise_http_error(exc)
        except (error.URLError, OSError) as exc:
            raise OmnirouteError("A solicitação ao Omniroute falhou.") from exc

    @staticmethod
    def _raise_http_error(exc: error.HTTPError) -> None:
        """Classifica o erro HTTP do Omniroute (B-03/B-04).

        429 e 4xx definitivos viram ``NonRetryableError``. O corpo da resposta
        não é propagado (D-04).
        """
        if is_non_retryable_status(exc.code):
            raise NonRetryableError(
                f"O Omniroute recusou a solicitação (HTTP {exc.code})."
            ) from exc
        raise OmnirouteError(describe_http_failure("Omniroute", exc.code)) from exc

    def is_available(self) -> bool:
        """Verifica se a chave API do Omniroute está configurada."""
        return bool(self.api_key)

    def health_check(self) -> dict:
        """Realiza uma verificação de saúde simples do Omniroute."""
        if not self.is_available():
            return {"available": False, "reason": "API key not configured"}
        return {"available": True, "model": self.model or "default", "api_key_configured": True}
