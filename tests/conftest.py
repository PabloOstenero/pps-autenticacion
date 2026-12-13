"""Fixtures comunes de los tests de backend (unitarios e integración).

La API guarda todo en memoria (`app/store.py`). Para que cada test sea
independiente, se toma una "foto" del estado inicial (catálogo de ejemplo +
usuarios de demostración) una sola vez por sesión y se restaura antes de cada
test. Así no se repite el hash bcrypt de los usuarios demo en cada test.
"""

from __future__ import annotations

import copy
from itertools import count

import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app

_ESTRUCTURAS = ("_videojuegos", "_usuarios", "_carritos", "_pedidos", "_refrescos_activos", "_refrescos_vistos")


def _foto() -> dict:
    return {nombre: copy.deepcopy(getattr(store, nombre)) for nombre in _ESTRUCTURAS}


def _restaurar(foto: dict) -> None:
    for nombre in _ESTRUCTURAS:
        actual = getattr(store, nombre)
        actual.clear()
        actual.update(copy.deepcopy(foto[nombre]))
    store._videojuego_ids = count(max(store._videojuegos, default=0) + 1)
    store._pedido_ids = count(max(store._pedidos, default=0) + 1)


@pytest.fixture(scope="session")
def estado_inicial() -> dict:
    """Arranca la app una vez (lifespan: semilla + usuarios demo) y guarda su estado."""
    _restaurar({nombre: type(getattr(store, nombre))() for nombre in _ESTRUCTURAS})
    with TestClient(app):
        pass
    return _foto()


@pytest.fixture
def estado_limpio(estado_inicial):
    """Deja el almacén como recién arrancado antes del test."""
    _restaurar(estado_inicial)
    yield
    _restaurar(estado_inicial)


@pytest.fixture
def almacen_vacio():
    """Almacén totalmente vacío (sin semilla ni usuarios) para tests unitarios."""
    _restaurar({nombre: type(getattr(store, nombre))() for nombre in _ESTRUCTURAS})
    yield store
    _restaurar({nombre: type(getattr(store, nombre))() for nombre in _ESTRUCTURAS})


@pytest.fixture
def client(estado_limpio):
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> dict:
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def cabeceras(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def owner(client) -> dict:
    return cabeceras(_login(client, "owner", "owner1234")["access_token"])


@pytest.fixture
def staff(client) -> dict:
    return cabeceras(_login(client, "staff", "staff1234")["access_token"])


@pytest.fixture
def cliente(client) -> dict:
    return cabeceras(_login(client, "client", "client1234")["access_token"])


@pytest.fixture
def registrar(client):
    """Registra un usuario nuevo y devuelve (cabeceras, respuesta_json)."""

    def _registrar(username: str, password: str = "secreta123"):
        r = client.post("/auth/registro", json={"username": username, "password": password})
        assert r.status_code == 201, r.text
        datos = r.json()
        return cabeceras(datos["access_token"]), datos

    return _registrar
