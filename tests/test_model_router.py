import pytest

from jarvis.brain.model_router import ModelRouter


def test_model_router_initializes():
    router = ModelRouter(
        provider="gemini",
        primary_model="gemini-pro-latest",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )
    assert router is not None
    assert router.provider == "gemini"


def test_resolve_model_gemini():
    router = ModelRouter(
        provider="gemini",
        primary_model="gemini-pro-latest",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )
    assert router.resolve_model("gemini") == "gemini-pro-latest"


def test_resolve_model_nvidia():
    router = ModelRouter(
        provider="gemini",
        primary_model="gemini-pro-latest",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )
    assert router.resolve_model("nvidia") == "nvidia/nemotron"


def test_resolve_model_omniroute():
    router = ModelRouter(
        provider="gemini",
        primary_model="gemini-pro-latest",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )
    assert router.resolve_model("omniroute") == "omniroute/default"


def test_lista_de_modelos_em_ordem_de_fallback():
    router = ModelRouter(
        provider="gemini",
        primary_model="modelo1, modelo2,modelo1",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )

    assert router.resolve_models("gemini") == ["modelo1", "modelo2"]
    assert router.resolve_model("gemini") == "modelo1"


def test_register_model_aceita_lista_separada_por_virgula():
    router = ModelRouter(
        provider="gemini",
        primary_model="gemini-pro-latest",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )
    router.register_model("nvidia", "modelo-a,modelo-b")

    assert router.resolve_models("nvidia") == ["modelo-a", "modelo-b"]
    assert router.resolve_model("nvidia") == "modelo-a"


def test_set_providers_and_resolve_fallback():
    router = ModelRouter(
        provider="gemini",
        primary_model="gemini-pro-latest",
        nvidia_model="nvidia/nemotron",
        omniroute_model="omniroute/default",
    )
    router.set_providers(["gemini", "nvidia", "omniroute"])
    assert router.resolve_fallback("gemini") == "nvidia"
    assert router.resolve_fallback("nvidia") == "omniroute"
    assert router.resolve_fallback("omniroute") is None
