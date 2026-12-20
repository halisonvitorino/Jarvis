"""Cliente para integração com Google Gemini API."""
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
)

MAX_RESPONSE_BYTES = 1024 * 1024  # 1 MiB máximo
MAX_GENERATED_TOKENS = 2048


class GeminiError(AIClientError):
    """Indica falha ao solicitar uma resposta ao Google Gemini."""


class GeminiClient(AIClient):
    """Cliente para interagir com o Google Generative AI API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        # Modelos compatíveis com a API v1beta
        self.model = model or "gemini-pro"
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"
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
        """Gera uma resposta usando o Google Gemini API.

        Args:
            prompt: Mensagem do usuário.
            system_prompt: Prompt do sistema (personalidade do assistente).
            model: Nome do modelo (vazio usa ``self.model``).
            temperature: Criatividade da resposta (0.0 a 2.0).
            top_p: Amostragem de núcleo (0.0 a 1.0).
            max_tokens: Número máximo de tokens gerados.

        Returns:
            Texto da resposta gerada.

        Raises:
            GeminiError: Se a solicitação falhar.
        """
        if not self.api_key:
            raise GeminiError(
                "Chave API do Gemini não configurada. "
                "Defina a variável de ambiente GEMINI_API_KEY ou "
                "configure JARVIS_GEMINI_API_KEY no .env"
            )

        # Construir o payload
        payload = {
            "contents": self._build_contents(prompt, system_prompt),
        }

        # Construir a URL da API
        model_name = model or self.model
        url = f"{self.base_url}/models/{model_name}:generateContent?key={self.api_key}"

        headers = {"Content-Type": "application/json"}

        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )

            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
                if len(response_bytes) > MAX_RESPONSE_BYTES:
                    raise GeminiError(
                        "A resposta do Gemini excede o limite permitido."
                    )

                body = json.loads(response_bytes.decode("utf-8"))

        except urllib.error.HTTPError as e:
            self._raise_http_error(e)
        except urllib.error.URLError as e:
            raise GeminiError(f"Erro de conexão ao Gemini: {e}") from e
        except Exception as e:
            raise GeminiError(f"Erro inesperado ao chamar Gemini: {e}") from e

        # Extrair a resposta do formato Gemini
        if not isinstance(body, dict):
            raise GeminiError("O Gemini retornou uma resposta inválida.")

        # Navegar pela estrutura de resposta
        try:
            text = (
                body.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
        except (AttributeError, IndexError, KeyError):
            # Tentar estrutura alternativa
            try:
                text = body.get("text", "")
            except Exception:
                raise GeminiError("O Gemini retornou uma resposta inválida.")

        if not isinstance(text, str) or not text.strip():
            raise GeminiError("O Gemini retornou uma resposta vazia.")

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

        A imagem vai na parte ``inline_data`` da API do Gemini.

        Raises:
            GeminiError: Se a solicitação falhar.
        """
        if not self.api_key:
            raise GeminiError(
                "Chave API do Gemini não configurada. "
                "Configure JARVIS_GEMINI_API_KEY no .env"
            )

        contents = self._build_contents(prompt, system_prompt)
        contents[-1]["parts"].append(
            {
                "inline_data": {
                    "mime_type": mime_type,
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            }
        )
        return self._request_text({"contents": contents}, model=model)

    def _request_text(self, payload: dict[str, Any], model: str | None = None) -> str:
        """Envia um payload para ``generateContent`` e devolve o texto."""
        model_name = model or self.model
        url = f"{self.base_url}/models/{model_name}:generateContent?key={self.api_key}"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
                if len(response_bytes) > MAX_RESPONSE_BYTES:
                    raise GeminiError(
                        "A resposta do Gemini excede o limite permitido."
                    )
                body = json.loads(response_bytes.decode("utf-8"))
        except urllib.error.HTTPError as e:
            self._raise_http_error(e)
        except urllib.error.URLError as e:
            raise GeminiError(f"Erro de conexão ao Gemini: {e}") from e

        if not isinstance(body, dict):
            raise GeminiError("O Gemini retornou uma resposta inválida.")

        try:
            text = (
                body.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
        except (AttributeError, IndexError, KeyError):
            text = body.get("text", "")

        if not isinstance(text, str) or not text.strip():
            raise GeminiError("O Gemini retornou uma resposta vazia.")
        return text.strip()

    @staticmethod
    def _build_contents(prompt: str, system_prompt: str | None) -> list[dict]:
        """Monta ``contents`` no formato do Gemini (sistema + usuário)."""
        contents: list[dict] = []
        if system_prompt:
            contents.append(
                {
                    "role": "user",
                    "parts": [{"text": system_prompt}],
                }
            )
        contents.append({"role": "user", "parts": [{"text": prompt}]})
        return contents

    @staticmethod
    def _stream_delta(payload: dict[str, Any]) -> str:
        """Extrai o delta de texto de um chunk SSE do Gemini."""
        try:
            parts = payload["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError):
            return ""
        if not isinstance(parts, list) or not parts:
            return ""
        text = parts[0].get("text") if isinstance(parts[0], dict) else None
        return text if isinstance(text, str) else ""

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        max_tokens: int = MAX_GENERATED_TOKENS,
    ):
        """Transmite a resposta do Gemini em deltas (C-006).

        Usa ``streamGenerateContent?alt=sse``; o restante do contrato é igual
        a ``generate``. Erros HTTP seguem a mesma classificação.
        """
        if not self.api_key:
            raise GeminiError(
                "Chave API do Gemini não configurada. "
                "Defina a variável de ambiente GEMINI_API_KEY ou "
                "configure JARVIS_GEMINI_API_KEY no .env"
            )

        payload = {"contents": self._build_contents(prompt, system_prompt)}
        model_name = model or self.model
        url = (
            f"{self.base_url}/models/{model_name}:streamGenerateContent"
            f"?alt=sse&key={self.api_key}"
        )
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                for chunk in iter_sse_payloads(response):
                    delta = self._stream_delta(chunk)
                    if delta:
                        yield delta
        except urllib.error.HTTPError as e:
            self._raise_http_error(e)
        except urllib.error.URLError as e:
            raise GeminiError(f"Erro de conexão ao Gemini: {e}") from e

    @staticmethod
    def _raise_http_error(exc: urllib.error.HTTPError) -> None:
        """Classifica o erro HTTP do Gemini (B-03).

        429 e 4xx definitivos viram ``NonRetryableError``: repetir não muda o
        resultado. O corpo da resposta não é propagado (D-04).
        """
        if is_non_retryable_status(exc.code):
            raise NonRetryableError(
                f"Gemini recusou a solicitação (HTTP {exc.code})."
            ) from exc
        raise GeminiError(describe_http_failure("Gemini", exc.code)) from exc

    def is_available(self) -> bool:
        """Verifica se a chave API do Gemini está configurada."""
        return bool(self.api_key)

    def health_check(self) -> dict:
        """Realiza uma verificação de saúde simples do Gemini."""
        if not self.is_available():
            return {"available": False, "reason": "API key not configured"}
        return {"available": True, "model": self.model, "api_key_configured": True}