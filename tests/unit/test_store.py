"""Tests unitarios del almacén en memoria (app/store.py)."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.models import VideojuegoCreate, VideojuegoUpdate

pytestmark = pytest.mark.unit


def _juego(store, titulo="Celeste", plataforma="PC", categoria="Plataformas", precio=10.0, stock=5, descripcion=None):
    return store.crear_videojuego(
        VideojuegoCreate(titulo=titulo, plataforma=plataforma, categoria=categoria,
                         precio=precio, stock=stock, descripcion=descripcion)
    )


# --------------------------------------------------------------------------- #
# Semilla
# --------------------------------------------------------------------------- #

def test_semilla_carga_catalogo_una_sola_vez(almacen_vacio):
    almacen_vacio.semilla()
    total = len(almacen_vacio.listar_videojuegos())
    assert total >= 5
    almacen_vacio.semilla()
    assert len(almacen_vacio.listar_videojuegos()) == total


# --------------------------------------------------------------------------- #
# Usuarios
# --------------------------------------------------------------------------- #

def test_crear_usuario_y_duplicado_sin_distinguir_mayusculas(almacen_vacio):
    assert almacen_vacio.crear_usuario("Ana", "hash").rol == "client"
    assert almacen_vacio.crear_usuario("ana", "otro") is None
    assert almacen_vacio.obtener_usuario("ANA").username == "Ana"


def test_usuario_publico_no_expone_el_hash(almacen_vacio):
    usuario = almacen_vacio.crear_usuario("ana", "hash-secreto")
    assert "hash-secreto" not in usuario.model_dump_json()


def test_listar_usuarios_ordenados(almacen_vacio):
    for nombre in ("zoe", "Ana", "bea"):
        almacen_vacio.crear_usuario(nombre, "h")
    assert [u.username for u in almacen_vacio.listar_usuarios()] == ["Ana", "bea", "zoe"]


def test_cambiar_rol(almacen_vacio):
    almacen_vacio.crear_usuario("ana", "h")
    assert almacen_vacio.cambiar_rol("ana", "staff").rol == "staff"
    assert almacen_vacio.cambiar_rol("nadie", "staff") is None


def test_eliminar_usuario_limpia_carrito_y_sesiones(almacen_vacio):
    juego = _juego(almacen_vacio)
    almacen_vacio.crear_usuario("ana", "h")
    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    almacen_vacio.registrar_refresh("jti-1", "ana")

    assert almacen_vacio.eliminar_usuario("ana") is True
    assert almacen_vacio.obtener_usuario("ana") is None
    assert almacen_vacio.refresco_es_activo("jti-1", "ana") is False
    assert almacen_vacio.eliminar_usuario("ana") is False


# --------------------------------------------------------------------------- #
# Videojuegos
# --------------------------------------------------------------------------- #

def test_filtros_y_orden_del_catalogo(almacen_vacio):
    _juego(almacen_vacio, "Zelda", "Switch", "Aventura", 60, 1, "Hyrule")
    _juego(almacen_vacio, "Celeste", "PC", "Plataformas", 10, 0, "Montaña")
    _juego(almacen_vacio, "Hades", "PC", "Roguelike", 25, 3)

    listar = almacen_vacio.listar_videojuegos
    assert [v.titulo for v in listar()] == ["Celeste", "Hades", "Zelda"]
    assert [v.titulo for v in listar(plataforma="PC")] == ["Celeste", "Hades"]
    assert [v.titulo for v in listar(categoria="aventura")] == ["Zelda"]
    assert [v.titulo for v in listar(buscar="MONTAÑA")] == ["Celeste"]
    assert [v.titulo for v in listar(disponibles=True)] == ["Hades", "Zelda"]
    assert [v.precio for v in listar(orden="precio_asc")] == [10, 25, 60]
    assert [v.precio for v in listar(orden="precio_desc")] == [60, 25, 10]


def test_actualizar_solo_campos_enviados(almacen_vacio):
    juego = _juego(almacen_vacio, precio=10, stock=5)
    actualizado = almacen_vacio.actualizar_videojuego(juego.id, VideojuegoUpdate(precio=7.5))
    assert actualizado.precio == 7.5
    assert actualizado.stock == 5
    assert almacen_vacio.actualizar_videojuego(999, VideojuegoUpdate(precio=1)) is None


def test_eliminar_videojuego_lo_quita_de_los_carritos(almacen_vacio):
    juego = _juego(almacen_vacio)
    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    assert almacen_vacio.eliminar_videojuego(juego.id) is True
    assert almacen_vacio.obtener_carrito("ana") == []
    assert almacen_vacio.eliminar_videojuego(juego.id) is False


# --------------------------------------------------------------------------- #
# Carrito
# --------------------------------------------------------------------------- #

def test_anadir_acumula_y_calcula_subtotal(almacen_vacio):
    juego = _juego(almacen_vacio, precio=9.99, stock=5)
    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    item, error = almacen_vacio.anadir_al_carrito("ana", juego.id, 2)
    assert error is None
    assert item.cantidad == 3
    assert item.subtotal == 29.97


def test_anadir_errores(almacen_vacio):
    juego = _juego(almacen_vacio, stock=2)
    assert almacen_vacio.anadir_al_carrito("ana", 999, 1) == (None, "no_existe")
    assert almacen_vacio.anadir_al_carrito("ana", juego.id, 3) == (None, "sin_stock")


def test_actualizar_item_carrito(almacen_vacio):
    juego = _juego(almacen_vacio, precio=5, stock=4)
    assert almacen_vacio.actualizar_item_carrito("ana", juego.id, 1) == (None, "no_en_carrito")

    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    item, error = almacen_vacio.actualizar_item_carrito("ana", juego.id, 4)
    assert (item.cantidad, item.subtotal, error) == (4, 20, None)
    assert almacen_vacio.actualizar_item_carrito("ana", juego.id, 5) == (None, "sin_stock")
    assert almacen_vacio.actualizar_item_carrito("ana", juego.id, 0) == (None, None)
    assert almacen_vacio.obtener_carrito("ana") == []


def test_actualizar_item_de_juego_desaparecido_lo_quita(almacen_vacio):
    juego = _juego(almacen_vacio)
    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    del almacen_vacio._videojuegos[juego.id]  # desaparece sin pasar por eliminar_videojuego
    assert almacen_vacio.actualizar_item_carrito("ana", juego.id, 1) == (None, "no_existe")
    assert almacen_vacio.obtener_carrito("ana") == []


def test_quitar_y_vaciar_carrito(almacen_vacio):
    a = _juego(almacen_vacio, "A")
    b = _juego(almacen_vacio, "B")
    almacen_vacio.anadir_al_carrito("ana", a.id, 1)
    almacen_vacio.anadir_al_carrito("ana", b.id, 1)
    assert almacen_vacio.eliminar_del_carrito("ana", a.id) is True
    assert almacen_vacio.eliminar_del_carrito("ana", a.id) is False
    almacen_vacio.vaciar_carrito("ana")
    assert almacen_vacio.obtener_carrito("ana") == []


def test_carritos_aislados_entre_usuarios(almacen_vacio):
    juego = _juego(almacen_vacio)
    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    assert almacen_vacio.obtener_carrito("bea") == []


# --------------------------------------------------------------------------- #
# Pedidos
# --------------------------------------------------------------------------- #

def test_pedido_con_carrito_vacio(almacen_vacio):
    assert almacen_vacio.crear_pedido("ana") == (None, "carrito_vacio")


def test_pedido_descuenta_stock_y_vacia_carrito(almacen_vacio):
    juego = _juego(almacen_vacio, precio=10, stock=5)
    almacen_vacio.anadir_al_carrito("ana", juego.id, 2)
    pedido, error = almacen_vacio.crear_pedido("ana")
    assert error is None
    assert (pedido.total, pedido.num_articulos, pedido.estado) == (20, 2, "pendiente")
    assert almacen_vacio.obtener_videojuego(juego.id).stock == 3
    assert almacen_vacio.obtener_carrito("ana") == []


def test_pedido_revalida_stock_antes_de_cobrar(almacen_vacio):
    juego = _juego(almacen_vacio, "Hades", stock=2)
    almacen_vacio.anadir_al_carrito("ana", juego.id, 2)
    almacen_vacio.actualizar_videojuego(juego.id, VideojuegoUpdate(stock=1))
    assert almacen_vacio.crear_pedido("ana") == (None, "sin_stock:Hades")


def test_pedido_de_juego_desaparecido(almacen_vacio):
    juego = _juego(almacen_vacio, "Hades")
    almacen_vacio.anadir_al_carrito("ana", juego.id, 1)
    del almacen_vacio._videojuegos[juego.id]
    assert almacen_vacio.crear_pedido("ana") == (None, "sin_stock:Hades")


def test_pedidos_privados_por_usuario(almacen_vacio):
    juego = _juego(almacen_vacio, stock=10)
    for usuario in ("ana", "bea"):
        almacen_vacio.anadir_al_carrito(usuario, juego.id, 1)
        almacen_vacio.crear_pedido(usuario)
    pedidos_ana = almacen_vacio.listar_pedidos("ANA")
    assert len(pedidos_ana) == 1
    assert almacen_vacio.obtener_pedido("bea", pedidos_ana[0].id) is None
    assert almacen_vacio.obtener_pedido("ana", 999) is None
    assert len(almacen_vacio.listar_todos_los_pedidos()) == 2


def test_compras_concurrentes_no_venden_mas_stock_del_que_hay(almacen_vacio):
    juego = _juego(almacen_vacio, stock=5)
    usuarios = [f"u{i}" for i in range(20)]
    for u in usuarios:
        almacen_vacio.anadir_al_carrito(u, juego.id, 1)

    with ThreadPoolExecutor(max_workers=10) as ex:
        resultados = list(ex.map(almacen_vacio.crear_pedido, usuarios))

    vendidos = sum(1 for pedido, _ in resultados if pedido)
    assert vendidos == 5
    assert almacen_vacio.obtener_videojuego(juego.id).stock == 0


# --------------------------------------------------------------------------- #
# Refresh tokens
# --------------------------------------------------------------------------- #

def test_ciclo_de_vida_del_refresh(almacen_vacio):
    almacen_vacio.registrar_refresh("j1", "Ana")
    assert almacen_vacio.refresco_es_activo("j1", "ana") is True
    assert almacen_vacio.consumir_refresh("j1") is True
    assert almacen_vacio.consumir_refresh("j1") is False  # ya rotado
    assert almacen_vacio.refresco_es_conocido("j1") is True  # pero se recuerda (reuso)
    assert almacen_vacio.refresco_es_conocido("j-desconocido") is False


def test_revocar_refrescos(almacen_vacio):
    for jti in ("a1", "a2"):
        almacen_vacio.registrar_refresh(jti, "ana")
    almacen_vacio.registrar_refresh("b1", "bea")

    almacen_vacio.revocar_refresh("a1")
    assert almacen_vacio.refresco_es_activo("a1", "ana") is False
    assert almacen_vacio.revocar_todos_los_refrescos("ana") == 1
    assert almacen_vacio.refresco_es_activo("b1", "bea") is True
