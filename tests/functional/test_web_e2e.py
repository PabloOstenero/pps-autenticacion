"""Tests funcionales E2E de la web Pixel Vault con Playwright.

Qué prueban:
- Flujos reales de usuario en el navegador: registro, login, catálogo, carrito,
  checkout, pedidos, publicación, administración, logout y control de acceso por rol.
- Se ejecutan contra el despliegue local o contra producción cambiando variables
  de entorno, sin modificar el código del test.

Requisitos:
    pip install -r requirements-dev.txt
    python -m playwright install chromium

Ejecución local (backend en :8000 y frontend en :5173):
    pytest tests/functional -v

Ejecución contra producción (suave, con usuario temporal):
    E2E_BASE_URL=https://pabloostenero.github.io/pps-autenticacion/ \\
    E2E_API_URL=https://pps-autenticacion.onrender.com \\
    pytest tests/functional -v -m "not destructive"
"""

from __future__ import annotations

import os
import re
import time
import uuid
from dataclasses import dataclass

import pytest
import requests
from playwright.sync_api import Page, expect


BASE_URL = os.getenv("E2E_BASE_URL", "http://localhost:5173/pps-autenticacion/").rstrip("/") + "/"
API_URL = os.getenv("E2E_API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = int(os.getenv("E2E_TIMEOUT_MS", "30000"))
PROD = "onrender.com" in API_URL or "github.io" in BASE_URL


@dataclass
class Creds:
    username: str
    password: str
    rol: str = "client"


@pytest.fixture(scope="session")
def api():
    s = requests.Session()
    s.headers["Accept"] = "application/json"
    # Render Free puede tardar en despertar; calentamos con reintentos.
    last = None
    for _ in range(6 if PROD else 1):
        try:
            r = s.get(f"{API_URL}/salud", timeout=30)
            if r.status_code == 200:
                return s
            last = f"{r.status_code} {r.text[:120]}"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(5)
    pytest.skip(f"API no disponible en {API_URL}/salud: {last}")


def api_post(api: requests.Session, path: str, json=None, token=None, expected=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = api.post(f"{API_URL}{path}", json=json, headers=headers, timeout=30)
    if expected is not None:
        assert r.status_code == expected, f"{path} -> {r.status_code} {r.text[:200]}"
    return r


def nuevas_creds(rol: str = "client") -> Creds:
    """Genera credenciales únicas SIN crearlas en la API.

    Útil cuando el alta se hace desde la propia UI (si no, el registro previo
    por API provoca un 409 y el test nunca llega a la tienda).
    """
    suffix = uuid.uuid4().hex[:10]
    return Creds(username=f"e2e_{rol}_{suffix}", password=f"Pw!{suffix}Aa1", rol=rol)


def crear_usuario(api: requests.Session, rol: str = "client") -> Creds:
    creds = nuevas_creds(rol)
    r = api_post(api, "/auth/registro", json={"username": creds.username, "password": creds.password}, expected=201)
    data = r.json()
    creds.rol = data["usuario"]["rol"]
    if rol != "client":
        # Promoción con cuenta owner de demo; solo funciona si la demo existe.
        owner = api_post(api, "/auth/login", json={"username": "owner", "password": "owner1234"})
        if owner.status_code == 200:
            tok = owner.json()["access_token"]
            p = api_post(api, f"/admin/usuarios/{creds.username}/rol", json={"rol": rol}, token=tok)
            if p.status_code == 200:
                creds.rol = rol
    return creds


@pytest.fixture(scope="session")
def usuario_cliente(api):
    return crear_usuario(api, "client")


@pytest.fixture(scope="session")
def usuario_owner(api):
    return Creds("owner", "owner1234", "owner")


@pytest.fixture(scope="session")
def usuario_staff(api):
    return Creds("staff", "staff1234", "staff")


@pytest.fixture
def pagina(page: Page):
    page.set_default_timeout(TIMEOUT)
    page.set_default_navigation_timeout(TIMEOUT)
    return page


def ir_a(pagina: Page, hash_ruta: str = "#/acceso"):
    pagina.goto(BASE_URL + hash_ruta, wait_until="domcontentloaded")
    # Vue tarda un instante en montar/hidratar.
    pagina.wait_for_timeout(300)


def login_ui(pagina: Page, creds: Creds):
    ir_a(pagina, "#/acceso")
    pagina.get_by_role("button", name="Iniciar sesión").first.click()
    pagina.get_by_label("Usuario").fill(creds.username)
    pagina.get_by_label("Contraseña").fill(creds.password)
    pagina.get_by_role("button", name="▶ Entrar").click()
    expect(pagina.get_by_role("heading", name="Tu próxima obsesión empieza aquí")).to_be_visible()


def abrir_menu(pagina: Page):
    btn = pagina.get_by_role("button", name="Menú de navegación")
    if pagina.locator("nav.menu-principal").is_visible():
        return
    btn.click()
    expect(pagina.locator("nav.menu-principal")).to_be_visible()


def navegar_menu(pagina: Page, texto: str):
    abrir_menu(pagina)
    # No exacto: enlaces como "Carrito" incluyen un badge de cantidad.
    pagina.locator("nav.menu-principal").get_by_role("button", name=re.compile(rf"^{re.escape(texto)}(\s|$)")).first.click()


# ---------------------------------------------------------------------------
# Smoke / salud / accesibilidad básica
# ---------------------------------------------------------------------------


@pytest.mark.smoke
def test_salud_api(api):
    r = api.get(f"{API_URL}/salud", timeout=30)
    assert r.status_code == 200
    assert r.json().get("estado") == "ok"


@pytest.mark.smoke
def test_cors_preflight(api):
    from urllib.parse import urlparse

    origin = "{uri.scheme}://{uri.netloc}".format(uri=urlparse(BASE_URL))
    r = api.options(
        f"{API_URL}/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
        timeout=30,
    )
    assert r.status_code in (200, 204)
    allow = r.headers.get("access-control-allow-origin", "")
    assert allow in (origin, "*")


# ---------------------------------------------------------------------------
# Flujos funcionales web
# ---------------------------------------------------------------------------


@pytest.mark.functional
def test_pantalla_acceso_muestra_formularios(pagina: Page):
    ir_a(pagina, "#/acceso")
    expect(pagina.get_by_text("// ACCESO AL SISTEMA")).to_be_visible()
    expect(pagina.get_by_role("button", name="Iniciar sesión")).to_be_visible()
    expect(pagina.get_by_role("button", name="Crear cuenta")).to_be_visible()
    expect(pagina.get_by_role("button", name="▶ Entrar")).to_be_visible()
    pagina.get_by_role("button", name="Crear cuenta").click()
    expect(pagina.get_by_role("button", name="✦ Crear cuenta")).to_be_visible()
    expect(pagina.get_by_text("mínimo 8 caracteres")).to_be_visible()


@pytest.mark.functional
def test_registro_login_y_logout(pagina: Page):
    # El alta la hace la interfaz; si ya existiera por API daría 409.
    creds = nuevas_creds("client")
    ir_a(pagina, "#/acceso")
    pagina.get_by_role("button", name="Crear cuenta").click()
    pagina.get_by_label("Usuario").fill(creds.username)
    pagina.get_by_label("Contraseña (mínimo 8 caracteres)").fill(creds.password)
    pagina.get_by_role("button", name="✦ Crear cuenta").click()
    expect(pagina.get_by_role("heading", name="Tu próxima obsesión empieza aquí")).to_be_visible()

    expect(pagina.locator(".usuario-chip")).to_contain_text(creds.username)
    abrir_menu(pagina)
    pagina.locator("nav.menu-principal").get_by_role("button", name="Salir", exact=True).click()
    expect(pagina.get_by_text("// ACCESO AL SISTEMA")).to_be_visible()


@pytest.mark.functional
def test_login_invalido_muestra_error(pagina: Page):
    ir_a(pagina, "#/acceso")
    pagina.get_by_label("Usuario").fill("noexiste")
    pagina.get_by_label("Contraseña").fill("malapass123")
    pagina.get_by_role("button", name="▶ Entrar").click()
    expect(pagina.locator(".avisos .toast.error").last).to_contain_text(
        re.compile(r"incorrect|invalid|error|credenciales", re.I), timeout=15000
    )


@pytest.mark.functional
def test_catalogo_busqueda_y_filtro(pagina: Page, usuario_cliente: Creds):
    login_ui(pagina, usuario_cliente)
    expect(pagina.get_by_text("// CATÁLOGO EN VIVO")).to_be_visible()
    expect(pagina.locator(".tarjeta-juego").first).to_be_visible()

    pagina.get_by_placeholder("Busca tu próximo juego…").fill("zzzz-no-existe-xyz")
    pagina.get_by_role("button", name="Filtrar").click()
    expect(pagina.get_by_text("No hay juegos que cumplan esos filtros")).to_be_visible()

    pagina.get_by_placeholder("Busca tu próximo juego…").fill("")
    pagina.get_by_role("button", name="Filtrar").click()
    expect(pagina.locator(".tarjeta-juego").first).to_be_visible()


@pytest.mark.functional
def test_carrito_checkout_y_pedido(pagina: Page, usuario_cliente: Creds):
    login_ui(pagina, usuario_cliente)

    # Añadir primer juego disponible.
    tarjeta = pagina.locator(".tarjeta-juego").filter(has=pagina.locator("button.boton-anadir:not([disabled])")).first
    expect(tarjeta).to_be_visible()
    titulo = tarjeta.locator("h3").inner_text().strip()
    tarjeta.get_by_role("button", name="＋ Añadir").click()
    expect(pagina.locator(".avisos .toast.exito").last).to_contain_text("Añadido", timeout=10000)

    navegar_menu(pagina, "Carrito")
    expect(pagina.get_by_role("heading", name="Carrito de compra")).to_be_visible()
    expect(pagina.locator(".linea-carrito")).to_contain_text(titulo)

    pagina.get_by_role("button", name="▶ Finalizar compra").click()
    expect(pagina.locator(".avisos .toast.exito").last).to_contain_text("Pedido #", timeout=15000)
    expect(pagina.get_by_role("heading", name="Mis pedidos")).to_be_visible()
    expect(pagina.locator(".pedido").first).to_contain_text(titulo)


@pytest.mark.functional
def test_staff_puede_publicar_juego(pagina: Page, usuario_staff: Creds):
    login_ui(pagina, usuario_staff)
    navegar_menu(pagina, "Publicar juego")
    expect(pagina.get_by_role("heading", name="Publicar un juego")).to_be_visible()

    nombre = f"E2E Juego {uuid.uuid4().hex[:6]}"
    pagina.get_by_label("Título").fill(nombre)
    pagina.get_by_label("Categoría").fill("Pruebas")
    pagina.get_by_label("Precio (€)").fill("9.99")
    pagina.get_by_label("Stock").fill("3")
    pagina.get_by_role("button", name="✦ Publicar").click()
    expect(pagina.locator(".avisos .toast.exito").last).to_contain_text("publicado", timeout=15000)

    expect(pagina.get_by_role("heading", name="Tu próxima obsesión empieza aquí")).to_be_visible()
    pagina.get_by_placeholder("Busca tu próximo juego…").fill(nombre)
    pagina.get_by_role("button", name="Filtrar").click()
    expect(pagina.locator(".tarjeta-juego")).to_contain_text(nombre)


@pytest.mark.functional
def test_owner_ve_usuarios_y_pedidos_tienda(pagina: Page, usuario_owner: Creds):
    login_ui(pagina, usuario_owner)
    navegar_menu(pagina, "Pedidos de la tienda")
    expect(pagina.get_by_role("heading", name="Pedidos de la tienda")).to_be_visible()

    navegar_menu(pagina, "Usuarios y roles")
    expect(pagina.get_by_role("heading", name="Usuarios y roles")).to_be_visible()
    expect(pagina.locator("table.tabla")).to_contain_text("owner")


@pytest.mark.functional
def test_rbac_cliente_no_ve_rutas_gestor(pagina: Page, usuario_cliente: Creds):
    login_ui(pagina, usuario_cliente)
    abrir_menu(pagina)
    expect(pagina.locator("nav.menu-principal")).not_to_contain_text("Publicar juego")
    expect(pagina.locator("nav.menu-principal")).not_to_contain_text("Usuarios y roles")

    # Guardia de router: acceder directamente redirige a tienda.
    ir_a(pagina, "#/usuarios")
    expect(pagina.get_by_role("heading", name="Tu próxima obsesión empieza aquí")).to_be_visible()
    ir_a(pagina, "#/publicar")
    expect(pagina.get_by_role("heading", name="Tu próxima obsesión empieza aquí")).to_be_visible()


@pytest.mark.functional
def test_sesion_persiste_al_recargar(pagina: Page, usuario_cliente: Creds):
    login_ui(pagina, usuario_cliente)
    pagina.reload(wait_until="domcontentloaded")
    expect(pagina.get_by_role("heading", name="Tu próxima obsesión empieza aquí")).to_be_visible(timeout=15000)
    abrir_menu(pagina)
    expect(pagina.locator(".usuario-chip")).to_contain_text(usuario_cliente.username)
