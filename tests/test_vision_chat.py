"""Visão multimodal no cérebro, com fallback e validação (D-007).

Os clientes são dublês. Nenhuma chamada sai para a rede.
"""

from __future__ import annotations

import base64
import io

from PIL import Image

from api_fixtures import create_test_manager
from jarvis.integrations.ai_client import AIClient
from jarvis.ui.api import create_app


def _png(width: int = 8, height: int = 8) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 100, 50)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class VisionClient(AIClient):
    """Cliente que aceita imagem e registra os argumentos."""

    def __init__(self, response: str = "vi a tela") -> None:
        self.response = response
        self.chamadas: list[dict] = []

    def generate(self, prompt, system_prompt=None, model=None, **kwargs) -> str:  # noqa: ANN001
        self.chamadas.append({"prompt": prompt, "model": model})
        return self.response

    def generate_with_image(
        self, prompt, image_bytes, mime_type, system_prompt=None, model=None, **kwargs
    ) -> str:  # noqa: ANN001
        self.chamadas.append(
            {
                "prompt": prompt,
                "image_bytes": image_bytes,
                "mime_type": mime_type,
                "model": model,
            }
        )
        return self.response

    def is_available(self) -> bool:
        return True

    def health_check(self) -> dict:
        return {"available": True}


class TextOnlyClient(AIClient):
    """Cliente sem visão: usa a implementação padrão da interface."""

    def __init__(self) -> None:
        self.recusas = 0

    def generate(self, prompt, system_prompt=None, model=None, **kwargs) -> str:  # noqa: ANN001
        return "resposta de texto"

    def is_available(self) -> bool:
        return True

    def health_check(self) -> dict:
        return {"available": True}


def _app(clientes: dict[str, AIClient]):
    manager = create_test_manager()
    for nome, cliente in clientes.items():
        anterior = manager.registry.spec(nome)
        manager.registry.register(
            nome, cliente, error_type=anterior.error_type, model=anterior.model
        )
    return create_app(manager=manager, tts=None, load_tts=False)


def _chat(cliente, **extra):
    sessao = cliente.post("/api/sessions", json={"title": "visão"}).json()
    corpo = {
        "session_id": sessao["session_id"],
        "message": "o que aparece na tela?",
        "image": _png(),
        "image_mime": "image/png",
        **extra,
    }
    return cliente.post("/api/chat", json=corpo)


def test_cliente_recebe_prompt_imagem_e_tipo(make_client) -> None:
    vision = VisionClient()
    cliente = make_client(_app({"gemini": vision}))

    resposta = _chat(cliente)

    assert resposta.status_code == 200
    assert resposta.json()["response"] == "vi a tela"
    chamada = vision.chamadas[-1]
    assert "o que aparece na tela?" in chamada["prompt"]
    assert chamada["mime_type"] == "image/png"
    assert chamada["image_bytes"].startswith(b"\x89PNG")


def test_provedor_sem_visao_usa_o_proximo(make_client) -> None:
    sem_visao = TextOnlyClient()
    com_visao = VisionClient("vi pelo segundo provedor")
    cliente = make_client(
        _app(
            {
                "gemini": sem_visao,
                "nvidia": com_visao,
                "omniroute": TextOnlyClient(),
                "ollama": TextOnlyClient(),
            }
        )
    )

    resposta = _chat(cliente)

    assert resposta.status_code == 200
    assert resposta.json()["response"] == "vi pelo segundo provedor"
    assert sem_visao.recusas == 0
    assert len(com_visao.chamadas) == 1


def test_todos_sem_visao_devolvem_503(make_client) -> None:
    cliente = make_client(
        _app(
            {
                "gemini": TextOnlyClient(),
                "nvidia": TextOnlyClient(),
                "omniroute": TextOnlyClient(),
                "ollama": TextOnlyClient(),
            }
        )
    )

    resposta = _chat(cliente)

    assert resposta.status_code == 503
    assert "vision_unsupported" in resposta.text


def test_tipo_de_imagem_invalido_devolve_422(make_client) -> None:
    cliente = make_client(_app({"gemini": VisionClient()}))

    resposta = _chat(cliente, image_mime="application/pdf")

    assert resposta.status_code == 422


def test_imagem_acima_do_limite_devolve_413(make_client) -> None:
    cliente = make_client(_app({"gemini": VisionClient()}))

    resposta = _chat(cliente, image=base64.b64encode(b"x" * (6 * 1024 * 1024)).decode())

    assert resposta.status_code == 413


def test_historico_nao_guarda_o_binario(make_client) -> None:
    cliente = make_client(_app({"gemini": VisionClient()}))
    sessao = cliente.post("/api/sessions", json={"title": "visão"}).json()

    for texto in ("primeira imagem", "segunda imagem"):
        cliente.post(
            "/api/chat",
            json={
                "session_id": sessao["session_id"],
                "message": texto,
                "image": _png(),
                "image_mime": "image/png",
            },
        )

    detalhe = cliente.get(f"/api/sessions/{sessao['session_id']}").json()
    conteudos = [mensagem["content"] for mensagem in detalhe["messages"]]

    assert any("primeira imagem" in texto for texto in conteudos)
    assert any("segunda imagem" in texto for texto in conteudos)
    assert all("[imagem]" in texto for texto in conteudos if "imagem" in texto)
    assert not any("iVBORw0KGgo" in texto for texto in conteudos)
