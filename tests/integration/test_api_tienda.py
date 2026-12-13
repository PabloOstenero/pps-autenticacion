"""Integración: catálogo, carrito, pedidos y administración con RBAC."""

import pytest

pytestmark = pytest.mark.integration

JUEGO = {"titulo": "Stardew Valley", "plataforma": "PC", "categoria": "Simulación",
         "precio": 14.99, "stock": 3, "descripcion": "Granja y pueblo."}


# --------------------------------------------------------------------------- #
# Catálogo (público + RBAC de escritura)
# --------------------------------------------------------------------------- #

def test_catalogo_publico_con_filtros_y_paginacion(client):
    todos = client.get("/videojuegos").json()
    assert len(todos) >= 5
    assert all(v["plataforma"] == "PC" for v in client.get("/videojuegos?plataforma=PC").json())
    assert len(client.get("/videojuegos?buscar=celeste").json()) == 1
    precios = [v["precio"] for v in client.get("/videojuegos?orden=precio_asc").json()]
    assert precios == sorted(precios)
    assert len(client.get("/videojuegos?limit=2&skip=1").json()) == 2


@pytest.mark.parametrize("consulta", ["orden=inyeccion", "limit=0", "limit=500", "skip=-1", "buscar="])
def test_catalogo_parametros_invalidos_422(client, consulta):
    assert client.get(f"/videojuegos?{consulta}").status_code == 422


def test_obtener_videojuego(client):
    primero = client.get("/videojuegos").json()[0]
    assert client.get(f"/videojuegos/{primero['id']}").json() == primero
    assert client.get("/videojuegos/999999").status_code == 404


def test_escritura_del_catalogo_requiere_sesion(client):
    assert client.post("/videojuegos", json=JUEGO).status_code == 401
    assert client.put("/videojuegos/1", json={"precio": 1}).status_code == 401
    assert client.delete("/videojuegos/1").status_code == 401


def test_client_no_modifica_el_catalogo(client, cliente):
    assert client.post("/videojuegos", json=JUEGO, headers=cliente).status_code == 403
    assert client.put("/videojuegos/1", json={"precio": 1}, headers=cliente).status_code == 403
    assert client.delete("/videojuegos/1", headers=cliente).status_code == 403


def test_staff_crea_y_edita_pero_no_borra(client, staff):
    creado = client.post("/videojuegos", json=JUEGO, headers=staff)
    assert creado.status_code == 201
    vid = creado.json()["id"]

    editado = client.put(f"/videojuegos/{vid}", json={"precio": 11.99}, headers=staff)
    assert editado.json()["precio"] == 11.99
    assert editado.json()["stock"] == JUEGO["stock"]
    assert client.put("/videojuegos/999999", json={"precio": 1}, headers=staff).status_code == 404
    assert client.delete(f"/videojuegos/{vid}", headers=staff).status_code == 403


def test_owner_borra_videojuegos(client, owner):
    vid = client.post("/videojuegos", json=JUEGO, headers=owner).json()["id"]
    assert client.delete(f"/videojuegos/{vid}", headers=owner).status_code == 204
    assert client.get(f"/videojuegos/{vid}").status_code == 404
    assert client.delete(f"/videojuegos/{vid}", headers=owner).status_code == 404


def test_crear_videojuego_invalido_422(client, staff):
    assert client.post("/videojuegos", json={**JUEGO, "precio": -5}, headers=staff).status_code == 422


def test_xss_se_guarda_como_texto(client, staff):
    # La API no interpreta HTML: lo guarda tal cual y lo devuelve como JSON
    # (el frontend lo escapa al pintarlo).
    payload = "<img src=x onerror=alert(1)>"
    r = client.post("/videojuegos", json={**JUEGO, "titulo": payload}, headers=staff)
    assert r.json()["titulo"] == payload
    assert r.headers["content-type"].startswith("application/json")


# --------------------------------------------------------------------------- #
# Carrito
# --------------------------------------------------------------------------- #

def _nuevo_juego(client, owner, **cambios):
    return client.post("/videojuegos", json={**JUEGO, **cambios}, headers=owner).json()["id"]


def test_carrito_requiere_sesion(client):
    assert client.get("/carrito").status_code == 401
    assert client.post("/carrito?videojuego_id=1").status_code == 401


def test_flujo_completo_del_carrito(client, owner, cliente):
    vid = _nuevo_juego(client, owner, precio=10, stock=3)

    r = client.post(f"/carrito?videojuego_id={vid}&cantidad=2", headers=cliente)
    assert r.status_code == 201
    assert (r.json()["num_articulos"], r.json()["total"]) == (2, 20)

    assert client.patch(f"/carrito/{vid}?cantidad=1", headers=cliente).json()["total"] == 10
    assert client.post(f"/carrito?videojuego_id={vid}&cantidad=99", headers=cliente).status_code == 409
    assert client.post("/carrito?videojuego_id=999999", headers=cliente).status_code == 404
    assert client.patch("/carrito/999999?cantidad=1", headers=cliente).status_code == 404
    assert client.patch(f"/carrito/{vid}?cantidad=50", headers=cliente).status_code == 409

    assert client.delete(f"/carrito/{vid}", headers=cliente).json()["num_articulos"] == 0
    assert client.delete(f"/carrito/{vid}", headers=cliente).status_code == 404


def test_cantidad_cero_elimina_y_vaciar(client, owner, cliente):
    vid = _nuevo_juego(client, owner)
    client.post(f"/carrito?videojuego_id={vid}", headers=cliente)
    assert client.patch(f"/carrito/{vid}?cantidad=0", headers=cliente).json()["items"] == []

    client.post(f"/carrito?videojuego_id={vid}", headers=cliente)
    assert client.delete("/carrito", headers=cliente).json() == {"items": [], "total": 0, "num_articulos": 0}


@pytest.mark.parametrize("consulta", ["cantidad=0", "cantidad=100", "cantidad=-1"])
def test_cantidades_invalidas_422(client, cliente, consulta):
    assert client.post(f"/carrito?videojuego_id=1&{consulta}", headers=cliente).status_code == 422


# --------------------------------------------------------------------------- #
# Pedidos
# --------------------------------------------------------------------------- #

def test_checkout_descuenta_stock_y_aisla_pedidos(client, owner, cliente, registrar):
    vid = _nuevo_juego(client, owner, precio=11.99, stock=3)
    assert client.post("/pedidos", headers=cliente).status_code == 409  # carrito vacío

    client.post(f"/carrito?videojuego_id={vid}&cantidad=2", headers=cliente)
    pedido = client.post("/pedidos", headers=cliente)
    assert pedido.status_code == 201
    pedido = pedido.json()
    assert (pedido["usuario"], pedido["total"], pedido["num_articulos"]) == ("client", 23.98, 2)
    assert client.get(f"/videojuegos/{vid}").json()["stock"] == 1
    assert client.get("/carrito", headers=cliente).json()["num_articulos"] == 0

    assert [p["id"] for p in client.get("/pedidos", headers=cliente).json()] == [pedido["id"]]
    assert client.get(f"/pedidos/{pedido['id']}", headers=cliente).status_code == 200

    otro, _ = registrar("otro_cliente")
    assert client.get("/pedidos", headers=otro).json() == []
    # El pedido ajeno responde 404 (no revela que exista).
    assert client.get(f"/pedidos/{pedido['id']}", headers=otro).status_code == 404


def test_checkout_sin_stock_por_cambio_posterior(client, owner, cliente):
    vid = _nuevo_juego(client, owner, titulo="Hades", stock=2)
    client.post(f"/carrito?videojuego_id={vid}&cantidad=2", headers=cliente)
    client.put(f"/videojuegos/{vid}", json={"stock": 1}, headers=owner)
    r = client.post("/pedidos", headers=cliente)
    assert r.status_code == 409
    assert "Hades" in r.json()["detail"]


# --------------------------------------------------------------------------- #
# Administración
# --------------------------------------------------------------------------- #

def test_admin_pedidos_solo_staff_y_owner(client, owner, staff, cliente):
    assert client.get("/admin/pedidos", headers=cliente).status_code == 403
    assert client.get("/admin/pedidos", headers=staff).status_code == 200
    assert client.get("/admin/pedidos", headers=owner).status_code == 200


def test_admin_usuarios_solo_owner(client, owner, staff, cliente):
    assert client.get("/admin/usuarios", headers=cliente).status_code == 403
    assert client.get("/admin/usuarios", headers=staff).status_code == 403
    nombres = {u["username"] for u in client.get("/admin/usuarios", headers=owner).json()}
    assert {"owner", "staff", "client"} <= nombres


def test_cambio_de_rol_tiene_efecto_inmediato(client, owner, registrar):
    h, _ = registrar("ascendido")
    assert client.post("/videojuegos", json=JUEGO, headers=h).status_code == 403
    r = client.patch("/admin/usuarios/ascendido/rol", json={"rol": "staff"}, headers=owner)
    assert r.json()["rol"] == "staff"
    # Mismo token, rol nuevo: el rol se lee del almacén, no del JWT.
    assert client.post("/videojuegos", json=JUEGO, headers=h).status_code == 201


def test_salvaguardas_del_owner(client, owner):
    assert client.patch("/admin/usuarios/nadie/rol", json={"rol": "staff"}, headers=owner).status_code == 404
    assert client.patch("/admin/usuarios/owner/rol", json={"rol": "client"}, headers=owner).status_code == 409
    assert client.delete("/admin/usuarios/owner", headers=owner).status_code == 409
    assert client.delete("/admin/usuarios/nadie", headers=owner).status_code == 404
    assert client.patch("/admin/usuarios/staff/rol", json={"rol": "superadmin"}, headers=owner).status_code == 422


def test_la_tienda_nunca_se_queda_sin_owner(client, owner, registrar, monkeypatch):
    from app.routers import admin

    # Segundo owner: ya se puede degradar o borrar a uno de ellos.
    registrar("socio")
    client.patch("/admin/usuarios/socio/rol", json={"rol": "owner"}, headers=owner)
    assert client.patch("/admin/usuarios/socio/rol", json={"rol": "staff"}, headers=owner).status_code == 200
    client.patch("/admin/usuarios/socio/rol", json={"rol": "owner"}, headers=owner)
    assert client.delete("/admin/usuarios/socio", headers=owner).status_code == 204

    # Rama defensiva: si el recuento de dueños fuese 1 (p. ej. por una carrera
    # entre dos peticiones), degradar o borrar a un owner se rechaza.
    registrar("unico")
    client.patch("/admin/usuarios/unico/rol", json={"rol": "owner"}, headers=owner)
    monkeypatch.setattr(admin, "_propietarios", lambda: ["solo-uno"])
    assert client.patch("/admin/usuarios/unico/rol", json={"rol": "client"}, headers=owner).status_code == 409
    assert client.delete("/admin/usuarios/unico", headers=owner).status_code == 409


def test_owner_elimina_usuario(client, owner, registrar):
    h, _ = registrar("borrable")
    assert client.delete("/admin/usuarios/borrable", headers=owner).status_code == 204
    # Su token deja de valer porque el usuario ya no existe.
    assert client.get("/auth/me", headers=h).status_code == 401
