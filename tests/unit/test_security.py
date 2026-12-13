"""Tests unitarios de app/security.py: hash de contraseñas, JWT y RBAC."""

from datetime import timedelta

import jwt
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import security
from app.models import Usuario

pytestmark = pytest.mark.unit


def _peticion(cabeceras: dict[str, str] | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (cabeceras or {}).items()],
    }
    return Request(scope)


# --------------------------------------------------------------------------- #
# Contraseñas (bcrypt)
# --------------------------------------------------------------------------- #

def test_hash_no_guarda_la_contrasena_en_claro():
    h = security.hashear_password("secreta123")
    assert h != "secreta123"
    assert h.startswith("$2")  # formato bcrypt


def test_hash_usa_sal_aleatoria():
    assert security.hashear_password("secreta123") != security.hashear_password("secreta123")


def test_verificar_password_correcta_e_incorrecta():
    h = security.hashear_password("secreta123")
    assert security.verificar_password("secreta123", h) is True
    assert security.verificar_password("otra-clave", h) is False


def test_verificar_password_con_hash_corrupto_devuelve_false():
    assert security.verificar_password("secreta123", "no-es-un-hash") is False


# --------------------------------------------------------------------------- #
# JWT
# --------------------------------------------------------------------------- #

def test_access_token_contiene_usuario_rol_y_tipo():
    token, segundos = security.crear_access_token("ana", "staff")
    payload = security.decodificar(token, "access")
    assert payload["sub"] == "ana"
    assert payload["rol"] == "staff"
    assert payload["tipo"] == "access"
    assert segundos == security.ACCESS_TOKEN_EXPIRE_MINUTES * 60


def test_refresh_token_tiene_jti_y_no_vale_como_access():
    token, jti, segundos = security.crear_refresh_token("ana")
    payload = security.decodificar(token, "refresh")
    assert payload["jti"] == jti
    assert segundos == security.REFRESH_TOKEN_EXPIRE_DAYS * 86400
    assert security.decodificar(token, "access") is None


def test_access_token_no_vale_como_refresh():
    token, _ = security.crear_access_token("ana", "client")
    assert security.decodificar(token, "refresh") is None


def test_token_caducado_se_rechaza_salvo_sin_verificar_exp():
    token, _ = security._codificar("ana", "refresh", timedelta(seconds=-10))
    assert security.decodificar(token, "refresh") is None
    assert security.decodificar(token, "refresh", verificar_exp=False)["sub"] == "ana"


def test_token_firmado_con_otra_clave_se_rechaza():
    falso = jwt.encode({"sub": "owner", "tipo": "access", "rol": "owner"}, "clave-del-atacante-de-al-menos-32-bytes", algorithm="HS256")
    assert security.decodificar(falso, "access") is None


def test_token_con_algoritmo_none_se_rechaza():
    sin_firma = jwt.encode({"sub": "owner", "tipo": "access"}, key=None, algorithm="none")
    assert security.decodificar(sin_firma, "access") is None


def test_token_basura_se_rechaza():
    assert security.decodificar("no-es-un-jwt", "access") is None


# --------------------------------------------------------------------------- #
# Extracción del token y dependencias de FastAPI
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    ("cabecera", "esperado"),
    [
        ("Bearer abc.def.ghi", "abc.def.ghi"),
        ("bearer   abc", "abc"),
        ("Basic dXNlcjpwYXNz", None),
        ("", None),
    ],
)
def test_token_de_peticion(cabecera, esperado):
    cabeceras = {"Authorization": cabecera} if cabecera else {}
    assert security._token_de_peticion(_peticion(cabeceras)) == esperado


def test_usuario_actual_sin_token_da_401(almacen_vacio):
    with pytest.raises(HTTPException) as e:
        security.usuario_actual(_peticion())
    assert e.value.status_code == 401


def test_usuario_actual_con_token_invalido_da_401(almacen_vacio):
    with pytest.raises(HTTPException) as e:
        security.usuario_actual(_peticion({"Authorization": "Bearer basura"}))
    assert e.value.status_code == 401


def test_usuario_actual_de_usuario_borrado_da_401(almacen_vacio):
    token, _ = security.crear_access_token("fantasma", "client")
    with pytest.raises(HTTPException) as e:
        security.usuario_actual(_peticion({"Authorization": f"Bearer {token}"}))
    assert e.value.status_code == 401


def test_usuario_actual_valido(almacen_vacio):
    almacen_vacio.crear_usuario("ana", "hash", "staff")
    token, _ = security.crear_access_token("ana", "staff")
    usuario = security.usuario_actual(_peticion({"Authorization": f"Bearer {token}"}))
    assert usuario.username == "ana"
    assert usuario.rol == "staff"


def test_usuario_actual_lee_el_rol_del_almacen_no_del_token(almacen_vacio):
    almacen_vacio.crear_usuario("ana", "hash", "client")
    token, _ = security.crear_access_token("ana", "owner")  # token dice owner
    usuario = security.usuario_actual(_peticion({"Authorization": f"Bearer {token}"}))
    assert usuario.rol == "client"


def _usuario(rol: str) -> Usuario:
    from datetime import datetime, timezone

    return Usuario(username="ana", rol=rol, creado=datetime.now(timezone.utc))


def test_requiere_roles_permite_rol_autorizado():
    dependencia = security.requiere_roles("owner", "staff")
    assert dependencia(_usuario("staff")).rol == "staff"


def test_requiere_roles_rechaza_con_403():
    dependencia = security.requiere_roles("owner")
    with pytest.raises(HTTPException) as e:
        dependencia(_usuario("client"))
    assert e.value.status_code == 403
    assert "client" in e.value.detail
