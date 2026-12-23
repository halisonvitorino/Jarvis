"""Validação de URLs e bloqueio de hosts locais ou privados.

Usado pela automação (Fase 5) e pela leitura de páginas web (item B).
A resolução de nomes fica isolada em ``host_addresses`` para os testes não
usarem a rede.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Callable, Optional
from urllib.parse import urlparse

ALLOWED_SCHEMES = frozenset({"http", "https"})
LOCAL_HOSTS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})


def validate_url(url: str) -> str:
    """Aceita só http/https com host e sem credenciais.

    Raises:
        ValueError: Esquema fora de http/https, URL sem host ou com
            credenciais.
    """
    text = str(url or "").strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES or not parsed.netloc:
        raise ValueError("A URL deve usar http ou https e ter um host.")
    if parsed.username or parsed.password:
        raise ValueError("A URL não pode conter credenciais.")
    return text


def host_addresses(host: str) -> set[str]:
    """Resolve o host. Isolado para os testes não usarem a rede."""
    return {info[4][0] for info in socket.getaddrinfo(host, None)}


def ensure_public_host(
    url: str, resolver: Optional[Callable[[str], set[str]]] = None
) -> None:
    """Recusa hosts locais, privados ou que não resolvem.

    Args:
        url: URL já validada por ``validate_url``.
        resolver: Função que resolve o host. Sem ela, usa ``host_addresses``.

    Raises:
        ValueError: Host local, privado ou sem endereço público.
    """
    resolve = resolver or host_addresses
    host = (urlparse(url).hostname or "").lower()
    if not host or host in LOCAL_HOSTS:
        raise ValueError("O endereço não pode ser local.")
    try:
        addresses = resolve(host)
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"Não foi possível resolver o host: {host}") from exc
    if not addresses:
        raise ValueError(f"O host não tem endereço: {host}")
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address.split("%", 1)[0])
        except ValueError as exc:
            raise ValueError(f"Endereço inválido para o host: {host}") from exc
        if not ip.is_global:
            raise ValueError("O endereço não pode ser local ou privado.")
