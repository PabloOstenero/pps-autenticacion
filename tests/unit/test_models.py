"""Tests unitarios de validación de los esquemas Pydantic (app/models.py)."""

import pytest
from pydantic import ValidationError

from app.models import LoginRequest, UsuarioCrear, UsuarioRolUpdate, VideojuegoCreate, VideojuegoUpdate

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("username", ["ana", "jugador_1", "a.b-c", "x" * 50])
def test_username_valido(username):
    assert UsuarioCrear(username=username, password="secreta123").username == username


@pytest.mark.parametrize("username", ["ab", "x" * 51, "con espacio", "<script>", "ñandú"])
def test_username_invalido(username):
    with pytest.raises(ValidationError):
        UsuarioCrear(username=username, password="secreta123")


@pytest.mark.parametrize("password", ["corta", "x" * 7, "x" * 73])
def test_password_fuera_de_rango(password):
    # Mínimo 8; máximo 72 porque bcrypt ignora lo que pase de 72 bytes.
    with pytest.raises(ValidationError):
        UsuarioCrear(username="ana", password=password)


def test_login_no_admite_campos_vacios():
    with pytest.raises(ValidationError):
        LoginRequest(username="", password="")


def test_rol_solo_admite_los_tres_roles():
    assert UsuarioRolUpdate(rol="staff").rol == "staff"
    with pytest.raises(ValidationError):
        UsuarioRolUpdate(rol="admin")


def test_videojuego_valores_por_defecto():
    v = VideojuegoCreate(titulo="Celeste", categoria="Plataformas", precio=9.99)
    assert (v.plataforma, v.stock, v.descripcion) == ("Multiplataforma", 0, None)


@pytest.mark.parametrize(
    "campos",
    [
        {"precio": -1},
        {"stock": -1},
        {"titulo": ""},
        {"plataforma": "Dreamcast"},
        {"descripcion": "x" * 1001},
    ],
)
def test_videojuego_invalido(campos):
    datos = {"titulo": "Celeste", "categoria": "Plataformas", "precio": 9.99, **campos}
    with pytest.raises(ValidationError):
        VideojuegoCreate(**datos)


def test_update_parcial_solo_marca_campos_enviados():
    cambios = VideojuegoUpdate(precio=5)
    assert cambios.model_dump(exclude_unset=True) == {"precio": 5}
