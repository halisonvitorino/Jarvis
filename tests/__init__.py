"""Pacote de testes.

Existe para que ``from tests.api_fixtures import ...`` funcione por caminho de
pacote real, e não por namespace implícito (N8). O ``conftest.py`` da raiz
continua colocando o projeto no ``sys.path``.
"""
