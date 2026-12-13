"""Integración: registro, login, refresco con rotación, logout y /auth/me."""

import pytest

pytestmark = pytest.mark.integration


def cabeceras(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_salud_y_raiz(client):
    assert client.get("/salud").json() == {"estado": "ok"}
    raiz = client.get("/").json()
    assert raiz["docs"] == "/docs"


def test_backend_no_sirve_el_frontend(client):
    assert client.get("/app/").status_code == 404


def test_registro_devuelve_tokens_y_rol_client(client):
    r = client.post("/auth/registro", json={"username": "nuevo", "password": "secreta123"})
    assert r.status_code == 201
    datos = r.json()
    assert datos["token_type"] == "bearer"
    assert datos["usuario"]["rol"] == "client"
    assert {"access_token", "refresh_token", "expires_in"} <= datos.keys()
    # Nunca se devuelve la contraseña ni su hash.
    assert "secreta123" not in r.text and "hash" not in r.text.lower()


def test_registro_duplicado_sin_distinguir_mayusculas(client, registrar):
    registrar("nuevo")
    r = client.post("/auth/registro", json={"username": "NUEVO", "password": "secreta123"})
    assert r.status_code == 409


@pytest.mark.parametrize("cuerpo", [
    {"username": "ab", "password": "secreta123"},
    {"username": "valido", "password": "corta"},
    {"username": "con espacio", "password": "secreta123"},
    {},
])
def test_registro_invalido_422(client, cuerpo):
    assert client.post("/auth/registro", json=cuerpo).status_code == 422


def test_login_correcto_e_incorrecto(client):
    ok = client.post("/auth/login", json={"username": "owner", "password": "owner1234"})
    assert ok.status_code == 200 and ok.json()["usuario"]["rol"] == "owner"

    for cuerpo in ({"username": "owner", "password": "mala-clave"}, {"username": "nadie", "password": "x"}):
        r = client.post("/auth/login", json=cuerpo)
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"
        # Mismo mensaje para usuario inexistente y clave mala: no revela qué usuarios existen.
        assert r.json()["detail"] == "Usuario o contraseña incorrectos"


def test_me_requiere_access_token(client, registrar):
    h, _ = registrar("ana_me")
    assert client.get("/auth/me", headers=h).json()["username"] == "ana_me"
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers=cabeceras("basura")).status_code == 401


def test_refresh_no_vale_como_access_ni_al_reves(client, registrar):
    _, datos = registrar("ana_tipos")
    assert client.get("/auth/me", headers=cabeceras(datos["refresh_token"])).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": datos["access_token"]}).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": "no-es-un-jwt"}).status_code == 401


def test_refresh_rota_el_token(client, registrar):
    _, datos = registrar("ana_rota")
    r = client.post("/auth/refresh", json={"refresh_token": datos["refresh_token"]})
    assert r.status_code == 200
    nuevo = r.json()
    assert nuevo["refresh_token"] != datos["refresh_token"]
    assert client.get("/auth/me", headers=cabeceras(nuevo["access_token"])).status_code == 200


def test_reuso_de_refresh_rotado_revoca_todas_las_sesiones(client, registrar):
    _, datos = registrar("ana_reuso")
    r1 = datos["refresh_token"]
    r2 = client.post("/auth/refresh", json={"refresh_token": r1}).json()["refresh_token"]

    reuso = client.post("/auth/refresh", json={"refresh_token": r1})
    assert reuso.status_code == 401
    assert "reutilizado" in reuso.json()["detail"]
    # El refresh vigente también ha quedado revocado.
    assert client.post("/auth/refresh", json={"refresh_token": r2}).status_code == 401


def test_refresh_bien_firmado_pero_nunca_emitido(client):
    # Firmado con la clave del servidor pero sin jti registrado: se rechaza
    # sin revocar nada (no es un reuso, es un token desconocido).
    from app import security

    token, _, _ = security.crear_refresh_token("owner")
    r = client.post("/auth/refresh", json={"refresh_token": token})
    assert r.status_code == 401
    assert r.json()["detail"] == "Refresh token inválido o caducado"


def test_registro_simultaneo_del_mismo_nombre(client, monkeypatch):
    # Carrera: dos registros iguales pasan la comprobación previa a la vez y el
    # almacén rechaza el segundo.
    from app import store

    monkeypatch.setattr(store, "crear_usuario", lambda *a, **k: None)
    r = client.post("/auth/registro", json={"username": "carrera", "password": "secreta123"})
    assert r.status_code == 409


def test_refresh_de_usuario_eliminado(client, registrar, owner):
    _, datos = registrar("ana_borrada")
    assert client.delete("/admin/usuarios/ana_borrada", headers=owner).status_code == 204
    assert client.post("/auth/refresh", json={"refresh_token": datos["refresh_token"]}).status_code == 401


def test_logout_revoca_el_refresh(client, registrar):
    h, datos = registrar("ana_logout")
    assert client.post("/auth/logout", json={"refresh_token": datos["refresh_token"]}).status_code == 204
    assert client.post("/auth/refresh", json={"refresh_token": datos["refresh_token"]}).status_code == 401
    # El access token no se revoca: es de vida corta y caduca solo.
    assert client.get("/auth/me", headers=h).status_code == 200


def test_logout_sin_cuerpo_o_con_token_basura_no_falla(client):
    assert client.post("/auth/logout").status_code == 204
    assert client.post("/auth/logout", json={"refresh_token": "basura"}).status_code == 204


def test_logout_todo_cierra_todas_las_sesiones(client, registrar):
    h, datos = registrar("ana_todo")
    otra = client.post("/auth/login", json={"username": "ana_todo", "password": "secreta123"}).json()

    assert client.post("/auth/logout-todo", headers=h).status_code == 204
    for refresh in (datos["refresh_token"], otra["refresh_token"]):
        assert client.post("/auth/refresh", json={"refresh_token": refresh}).status_code == 401
    assert client.post("/auth/logout-todo").status_code == 401


def test_cors_permite_el_origen_del_frontend(client):
    origen = "http://localhost:5173"
    r = client.options("/auth/login", headers={
        "Origin": origen,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    })
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origen


def test_cors_no_permite_origenes_desconocidos(client):
    r = client.get("/videojuegos", headers={"Origin": "https://atacante.example"})
    assert "access-control-allow-origin" not in r.headers
