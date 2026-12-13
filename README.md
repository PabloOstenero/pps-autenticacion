# Pixel Vault — Tienda de Videojuegos (FastAPI + Vue 3)

Aplicación web **distribuida**: un **backend** de API REST con **FastAPI** y un
**frontend** separado con **Vue 3 + Vite**. Autenticación **JWT** (access + refresh
con rotación) y **control de acceso por roles** (RBAC).

Los datos se guardan **en memoria** (se pierden al reiniciar el servidor): no hace
falta base de datos ni persistencia.

## Características

| Requisito | Cómo se cumple |
| --------- | -------------- |
| Backend con framework Python | **FastAPI** (`app/`) |
| Frontend separado | **Vue 3 + Vite** en su propio proyecto (`frontend/`), consume la API por HTTP (CORS) |
| Registro de usuarios (claves seguras) | Hash **bcrypt** (nunca en claro); validación de contraseña mínima |
| Sistema de roles (mínimo 3) | **`owner`** (administrador), **`staff`** (gestor) y **`client`** (cliente), aplicados de verdad (RBAC en cada endpoint) |
| API REST con **JWT** | Access token + **refresh token con rotación, detección de reuso y revocación** |

## Estructura

```
PPS-tienda-prueba/
├── app/                     # BACKEND (FastAPI)
│   ├── main.py              # App, CORS, lifespan y montaje de routers
│   ├── models.py            # Esquemas Pydantic
│   ├── security.py          # bcrypt + JWT (access/refresh) + RBAC
│   ├── store.py             # Almacén en memoria (usuarios, catálogo, carrito, pedidos y refresh tokens)
│   └── routers/
│       ├── auth.py          # registro, login, refresh, logout, /me
│       ├── videojuegos.py   # CRUD del catálogo
│       ├── carrito.py       # Carrito de la compra
│       ├── pedidos.py       # Checkout y consulta de pedidos
│       └── admin.py         # Pedidos de la tienda y gestión de usuarios/roles
├── frontend/                # FRONTEND (Vue 3 + Vite)  ← proyecto independiente
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   ├── vitest.config.js     # tests unitarios + umbrales de cobertura
│   ├── src/
│   │   ├── main.js          # arranque (Pinia + router)
│   │   ├── api.js           # cliente HTTP con refresco automático de JWT
│   │   ├── tokens.js        # almacenamiento de tokens
│   │   ├── router.js        # rutas + guardas por rol
│   │   ├── styles.css       # tema neón/synthwave
│   │   ├── components/      # cabecera + menú hamburguesa
│   │   └── views/           # una vista por "página"
│   └── tests/unit/          # tests unitarios (Vitest)
├── tests/
│   ├── conftest.py          # fixtures: TestClient y almacén limpio por test
│   ├── unit/                # unitarios: seguridad, almacén y modelos
│   ├── integration/         # integración de la API con TestClient
│   ├── functional/          # E2E web con Playwright + pytest
│   │   └── test_web_e2e.py
│   └── stress/              # Rendimiento, estrés y comprobaciones anti-DDoS
│       └── stress_test.py
├── scripts/                 # utilidades de CI (resúmenes, espera de servicios)
├── .github/
│   ├── workflows/           # tests.yml (CI) y deploy-frontend.yml (Pages)
│   └── dependabot.yml       # actualizaciones automáticas de dependencias
├── requirements.in          # dependencias directas de la API
├── requirements.txt         # lockfile generado (versiones exactas + hashes)
├── requirements-dev.in      # dependencias de desarrollo y tests
├── requirements-dev.txt     # lockfile generado (versiones exactas + hashes)
├── pytest.ini
├── ruff.toml                # análisis estático (incluye reglas de seguridad)
├── smoke_test.py            # 62 comprobaciones contra la API en ejecución
└── README.md
```

## Arranque

Necesitas **dos procesos**: backend y frontend.

### 1) Backend (FastAPI)

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
```

- API: http://127.0.0.1:8000
- Swagger: http://127.0.0.1:8000/docs
- Estado: http://127.0.0.1:8000/salud

> Los orígenes permitidos por CORS se configuran con `CORS_ORIGINS`
> (por defecto `http://localhost:5173,http://127.0.0.1:5173`).

### 2) Frontend (Vue 3 + Vite)

```bash
cd frontend
npm install
npm run dev
```

- Interfaz: **http://localhost:5173**

El frontend lee la URL de la API de `VITE_API_URL` (ver `frontend/.env.example`,
por defecto `http://127.0.0.1:8000`).

### Usuarios de demostración

| Usuario  | Contraseña   | Rol      | Puede hacer |
| -------- | ------------ | -------- | ----------- |
| `owner`  | `owner1234`  | `owner`  | Todo: catálogo (incluido borrar), usuarios/roles y pedidos de la tienda |
| `staff`  | `staff1234`  | `staff`  | Gestionar el catálogo (crear/editar) y ver los pedidos de la tienda; también compra |
| `client` | `client1234` | `client` | Comprar: catálogo, carrito y **solo sus** pedidos |

Las cuentas nuevas se registran con rol `client`.

## Autenticación: JWT con **access + refresh**

1. `POST /auth/registro` y `POST /auth/login` devuelven un **par de tokens**:
   - **access token** — vida corta (15 min). Se envía en cada petición como
     `Authorization: Bearer <access_token>`.
   - **refresh token** — vida larga (7 días). **Solo** sirve para pedir un nuevo
     access token en `POST /auth/refresh`.
2. El campo `tipo` del JWT (`access`/`refresh`) impide usar un refresh como access
   y viceversa.
3. **Rotación:** cada `/auth/refresh` invalida el refresh usado y emite uno nuevo.
   Cada refresh tiene un `jti` que el servidor registra.
4. **Detección de reuso:** si llega un refresh ya rotado (posible robo), se
   **revocan todas** las sesiones de ese usuario y se responde `401`.
5. **Revocación:** `POST /auth/logout` invalida el refresh presentado;
   `POST /auth/logout-todo` cierra todas las sesiones del usuario.
6. En el frontend, `api.js` **refresca automáticamente**: si una petición recibe
   `401`, pide un par nuevo y la reintenta. El refresco es *single-flight* (varias
   peticiones con el token caducado comparten un único refresco).

El rol se lee **siempre del almacén**, no del token: cambiar o revocar un rol
surte efecto de inmediato aunque el token siga siendo válido.

## Roles y permisos (RBAC)

| Acción                                              | `client` | `staff` | `owner` |
| --------------------------------------------------- | :------: | :-----: | :-----: |
| Ver catálogo (`GET /videojuegos*`)                  |    ✅    |   ✅    |   ✅    |
| Carrito y **pedidos propios**                       |    ✅    |   ✅    |   ✅    |
| Crear / editar videojuegos                          |    ❌    |   ✅    |   ✅    |
| **Borrar** videojuegos (destructivo)                |    ❌    |   ❌    |   ✅    |
| Ver pedidos de todos los clientes (`/admin/pedidos`) |    ❌    |   ✅    |   ✅    |
| Listar usuarios, cambiar rol, eliminar (`/admin/*`) |    ❌    |   ❌    |   ✅    |

- Sin sesión → **401**; rol insuficiente → **403**.
- Un `client` **nunca** ve el carrito ni los pedidos de otro: pedir el pedido de
  otra persona devuelve **404** (no revela que exista).
- El `owner` no puede quitarse su rol ni eliminarse a sí mismo, y la tienda **nunca
  se queda sin ningún dueño** (**409**).
- `security.py` define `requiere_roles(...)`, `SoloStaff` y `SoloOwner`.

### Decisiones de seguridad

- **Contraseñas** con hash **bcrypt** (nunca en claro ni reversibles).
- **JWT** firmado con `HS256`. Define `SECRET_KEY` por entorno en producción (si no,
  se genera una aleatoria en cada arranque).
- **Access token** de vida corta y **refresh token** largo, con **rotación**,
  **detección de reuso** y **revocación**.
- En el frontend, los tokens se guardan en `localStorage` (compromiso habitual en
  SPAs que consumen una API en otro origen). La alternativa más segura en
  producción es usar cookies **httpOnly** emitidas por un BFF del mismo origen
  (así el JavaScript nunca ve los tokens).
- El frontend escapa el texto que pinta (Vue lo hace por defecto) → evita XSS
  almacenado desde títulos/descripciones.

### Variables de entorno (backend)

| Variable                      | Por defecto                          | Descripción |
| ----------------------------- | ------------------------------------ | ----------- |
| `SECRET_KEY`                  | aleatoria                            | Clave de firma del JWT (fija en producción) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15`                                 | Validez del access token |
| `REFRESH_TOKEN_EXPIRE_DAYS`   | `7`                                  | Validez del refresh token |
| `CORS_ORIGINS`                | `http://localhost:5173,http://127.0.0.1:5173` | Orígenes permitidos para el frontend |

## Endpoints

### Autenticación

| Método | Ruta                 | Descripción |
| ------ | -------------------- | ----------- |
| POST   | `/auth/registro`     | Crear cuenta e iniciar sesión (201; 409 si existe) |
| POST   | `/auth/login`        | Iniciar sesión → `{access_token, refresh_token, usuario}` |
| POST   | `/auth/refresh`      | Nuevo par de tokens rotando el refresh (401 si inválido/reutilizado) |
| POST   | `/auth/logout`       | Revoca el refresh presentado (204) |
| POST   | `/auth/logout-todo`  | Revoca todas las sesiones del usuario (204) |
| GET    | `/auth/me`           | Usuario autenticado (401 si no hay sesión) |

### Videojuegos

| Método | Ruta                | Auth        | Descripción |
| ------ | ------------------- | ----------- | ----------- |
| GET    | `/videojuegos`      | No          | Listar. Filtros: `plataforma`, `categoria`, `buscar`, `disponibles`, `orden`, `skip`, `limit` |
| GET    | `/videojuegos/{id}` | No          | Obtener uno (404) |
| POST   | `/videojuegos`      | staff/owner | Crear (201; 403 si el rol es insuficiente) |
| PUT    | `/videojuegos/{id}` | staff/owner | Actualizar campos enviados (404) |
| DELETE | `/videojuegos/{id}` | owner       | Eliminar (204/404). También lo quita de los carritos |

### Carrito (sesión; propio de cada usuario)

| Método | Ruta | Descripción |
| ------ | ---- | ----------- |
| GET    | `/carrito` | Ver artículos, total y número de artículos |
| POST   | `/carrito?videojuego_id=&cantidad=` | Añadir o acumular (404/409 sin stock) |
| PATCH  | `/carrito/{id}?cantidad=` | Cambiar cantidad (0 elimina) |
| DELETE | `/carrito/{id}` | Quitar un artículo (404) |
| DELETE | `/carrito` | Vaciar |

### Pedidos (sesión; solo los propios)

| Método | Ruta | Descripción |
| ------ | ---- | ----------- |
| POST   | `/pedidos` | Finalizar compra: descuenta stock y vacía el carrito (409 si vacío/sin stock) |
| GET    | `/pedidos` | Mis pedidos |
| GET    | `/pedidos/{id}` | Uno de mis pedidos (404 si es de otro) |

### Administración

| Método | Ruta                      | Auth        | Descripción |
| ------ | ------------------------- | ----------- | ----------- |
| GET    | `/admin/pedidos`          | staff/owner | Pedidos de **todos** los clientes |
| GET    | `/admin/usuarios`         | owner       | Listar usuarios con su rol |
| PATCH  | `/admin/usuarios/{u}/rol` | owner       | Cambiar rol (`{"rol": "client\|staff\|owner"}`) |
| DELETE | `/admin/usuarios/{u}`     | owner       | Eliminar usuario (204) |

## Frontend (Vue 3)

SPA con estética neón / synthwave (**Pixel Vault**): fondo animado, tipografías
Orbitron + Rajdhani, tarjetas con glassmorphism, chips de plataforma con color
propio y microanimaciones. La navegación se hace con un **menú hamburguesa** en la
cabecera; cada sección es una "página" con su propia URL.

| Ruta               | Página               | Acceso            |
| ------------------ | -------------------- | ----------------- |
| `/tienda`          | Catálogo (+ filtros) | todos             |
| `/carrito`         | Carrito              | todos             |
| `/pedidos`         | Mis pedidos          | todos             |
| `/publicar`        | Publicar juego       | `staff` / `owner` |
| `/pedidos-tienda`  | Pedidos de la tienda | `staff` / `owner` |
| `/usuarios`        | Usuarios y roles     | `owner`           |
| `/acceso`          | Login / registro     | sin sesión        |

El menú solo muestra las secciones permitidas por el rol; si se escribe a mano una
ruta restringida, el router redirige a `/tienda`. Esto es solo UX: **el backend
valida el rol en cada petición**.

## Tests

| Tipo | Dónde | Herramienta | Cuántos |
| ---- | ----- | ----------- | ------- |
| Unitarios backend | `tests/unit/` | pytest | seguridad (bcrypt, JWT, RBAC), almacén y validación de modelos |
| Integración backend | `tests/integration/` | pytest + `TestClient` de FastAPI | toda la API (auth, catálogo, carrito, pedidos, admin, CORS) sin levantar servidor |
| Integración contra la API real | `smoke_test.py` | HTTP directo | 62 comprobaciones con la API arrancada |
| Unitarios frontend | `frontend/tests/unit/` | Vitest + jsdom | cliente HTTP con refresco de JWT, tokens, stores, guardas del router y avisos |
| Funcionales (E2E) | `tests/functional/` | Playwright + pytest | 11 flujos reales en Chromium |
| Rendimiento y estrés | `tests/stress/stress_test.py` | script propio (concurrencia) | cargas de lectura, abusos y recuperación, con umbrales |

Cobertura actual: **100 %** del backend (líneas y ramas, mínimo exigido en CI: 90 %)
y **~99 %** de la lógica del frontend (mínimos exigidos: 90 % líneas/funciones/sentencias, 85 % ramas).

### 1. Unitarios e integración del backend (pytest)

No necesitan servidor: los de integración usan el `TestClient` de FastAPI y cada
test parte del almacén recién arrancado (fixtures en `tests/conftest.py`).

```bash
pip install -r requirements-dev.txt
pytest tests/unit tests/integration --cov=app --cov-branch --cov-report=term-missing
```

Algunos casos destacados: tokens firmados con otra clave o con `alg: none`
rechazados, el rol se lee del almacén y no del token, rotación y **detección de
reuso** del refresh token, mismo mensaje de error para usuario inexistente y clave
incorrecta, CORS solo para orígenes permitidos, aislamiento de carritos y pedidos
entre usuarios y **compras concurrentes que no venden más stock del que hay**.

### 2. Unitarios del frontend (Vitest)

```bash
cd frontend
npm run test            # tests
npm run test:coverage   # tests + cobertura (falla si baja de los mínimos)
```

Las vistas `.vue` se prueban de extremo a extremo con Playwright (apartado 4).

### 3. Integración contra la API en ejecución (smoke)

Comprueba con la API **arrancada de verdad** (uvicorn) que responde y que las reglas
de seguridad siguen funcionando. No usa navegador: hace peticiones HTTP directas.

```bash
python smoke_test.py
```

**62 comprobaciones**: API pública, registro (y que nunca se devuelve la
contraseña), login y roles, **separación access/refresh**, **refresco con rotación y
detección de reuso**, logout, **CORS**, endpoints protegidos (401), **RBAC** completo
(403/404) y **aislamiento entre usuarios**.

### 4. Tests funcionales web (E2E con Playwright)

**Qué son:** un test funcional comprueba que la aplicación hace lo que el usuario
espera desde su interfaz. En E2E (*end-to-end*), Playwright abre un navegador real,
pulsa botones, rellena formularios y verifica el resultado, igual que lo haría una
persona.

Cubren: acceso/registro, login inválido, catálogo y filtros, añadir al carrito,
checkout, pedido visible, publicación de juego (staff), paneles de owner, control de
acceso por rol, persistencia de sesión al recargar y logout.

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium

# Local: con backend en :8000 y frontend en :5173
pytest tests/functional -v
```

Contra producción (usa usuarios temporales; Render Free puede tardar en despertar):

```bash
E2E_BASE_URL=https://pabloostenero.github.io/pps-autenticacion/ \
E2E_API_URL=https://pps-autenticacion.onrender.com \
pytest tests/functional -v
```

Variables: `E2E_BASE_URL`, `E2E_API_URL`, `E2E_TIMEOUT_MS`.

### 5. Tests de rendimiento, estrés y comprobaciones anti-DDoS

**Qué son:** un test de estrés somete la aplicación a muchas peticiones concurrentes
para medir latencia, errores y disponibilidad bajo carga. No busca "romper" la app,
sino observar cómo se comporta cuando recibe más tráfico del normal.

**Qué es DDoS:** *Distributed Denial of Service* es un ataque donde muchas máquinas
envían tráfico masivo para agotar recursos (CPU, memoria, red o workers) y dejar el
servicio inaccesible. En este proyecto no lanzamos un DDoS real; simulamos patrones
abusivos pequeños y controlados para comprobar robustez.

El script `tests/stress/stress_test.py` incluye:

- **Carga de lectura**: ráfagas concurrentes a `GET /salud` y `GET /videojuegos`.
- **Ráfaga de login inválido**: simula fuerza bruta/credential stuffing; se espera 401/4xx, nunca 5xx.
- **Payload grande**: cuerpo excesivo; se espera rechazo controlado (4xx/413/422).
- **Body inválido**: valida que Pydantic responde 422/4xx, no 500.
- **Preflight CORS**: comprueba que las OPTIONS siguen respondiendo bajo carga.
- **Recuperación**: tras la carga, `/salud` debe responder 200.

**Criterios de aceptación** (si alguno falla, el script termina con código 1 y el job de CI falla):

| Criterio | Local / CI | Producción |
| -------- | ---------- | ---------- |
| Respuestas 5xx en cualquier escenario | 0 | 0 |
| Latencia p95 de las cargas de lectura | ≤ 1000 ms | ≤ 5000 ms |
| Tasa de error de las cargas de lectura | ≤ 1 % | ≤ 5 % |
| Abusos (login inválido, payload grande, body inválido) | rechazados con 4xx | rechazados con 4xx |
| `/salud` tras la carga | 200 | 200 |

Mide media, p50, p95, p99 y máximo por escenario, y puede guardar el informe en
JSON y Markdown (en CI se publica en el resumen de la ejecución y como artefacto).

```bash
# Local (con informes)
python tests/stress/stress_test.py --profile local --report-json reports/stress.json --report-md reports/stress.md

# Umbrales a medida
python tests/stress/stress_test.py --profile local --max-p95-ms 500 --max-error-rate 0

# Producción (requiere guardia explícita y usa carga conservadora)
ALLOW_STRESS_PROD=1 python tests/stress/stress_test.py --profile prod
```

> **Nota:** la app no implementa rate limiting (429) por sí misma. Para producción
> real se recomienda limitar tasa en el borde (WAF/CDN/nginx/slowapi) y alertas de
> disponibilidad. Los tests reportan la ausencia de 429 como observación, no como fallo
> del script.

### 6. Análisis estático (ruff)

```bash
ruff check .
```

Configuración en `ruff.toml`: estilo, errores comunes (pyflakes, bugbear), orden de
imports y **reglas de seguridad de Bandit** (`S`).

## Integración continua (GitHub Actions)

El workflow [`.github/workflows/tests.yml`](.github/workflows/tests.yml) se ejecuta en
cada `push` a `main`, en cada pull request, a mano (`workflow_dispatch`) y cada lunes
de forma programada (para detectar vulnerabilidades nuevas aunque el código no
cambie). Todo corre dentro del runner, sin tocar producción:

```
lint ─┐
deps-python ─┐          (independientes: no bloquean ni dependen de los tests)
deps-js ─────┘
backend (Python 3.12 y 3.13) ─┐
frontend ─────────────────────┼─► e2e
smoke ────────────────────────┴─► stress
```

| Job | Qué hace | Informe |
| --- | -------- | ------- |
| **Lint** | `ruff check .` con anotaciones en el código | — |
| **Dependencias Python** | `pip-audit` sobre los lockfiles (incluye dependencias transitivas y comprueba sus hashes). Falla con cualquier vulnerabilidad conocida | Resumen + artefacto `informe-pip-audit` (MD y JSON) |
| **Dependencias JavaScript** | `npm audit` sobre `package-lock.json` (falla con cualquier vulnerabilidad, incluidas las de desarrollo) y `npm audit signatures` (firmas y atestaciones de las dependencias de producción) | Resumen + artefacto `informe-npm-audit` |
| **Backend** | Tests unitarios e integración con cobertura mínima del 90 %, en una matriz Python 3.12 / 3.13 | Resumen con tabla de tests y cobertura + artefacto (JUnit, `coverage.xml`, HTML) |
| **Frontend** | Tests de Vitest con cobertura mínima y build de Vite | Resumen + artefacto (JUnit, cobertura) |
| **Smoke** | Arranca la API con uvicorn y ejecuta `smoke_test.py` | Resumen |
| **E2E** | Levanta la API y el frontend compilado (`vite preview`) y ejecuta Playwright en Chromium | Resumen + artefacto con JUnit, trazas y capturas de los fallos |
| **Estrés** | `stress_test.py` con umbrales de p95 y tasa de error | Resumen con la tabla de latencias + artefacto (JSON y MD) |

Buenas prácticas aplicadas: permisos mínimos (`contents: read`), *actions* fijadas
por SHA de commit, caché de pip y npm, `timeout-minutes` en cada job, cancelación de
ejecuciones obsoletas (`concurrency`), resúmenes en la propia ejecución y artefactos
descargables.

El despliegue del frontend a GitHub Pages
([`deploy-frontend.yml`](.github/workflows/deploy-frontend.yml)) **solo se lanza si
el workflow de tests termina en verde** sobre `main`, y despliega exactamente ese commit.

## Dependencias fijadas y actualizaciones

| Lenguaje | Se edita | Lockfile (se genera) |
| -------- | -------- | -------------------- |
| Python (API) | `requirements.in` | `requirements.txt` |
| Python (desarrollo y tests) | `requirements-dev.in` | `requirements-dev.txt` |
| JavaScript | `frontend/package.json` | `frontend/package-lock.json` |

Los lockfiles de Python tienen **versiones exactas y hash SHA-256** de cada paquete
(también de las dependencias transitivas): `pip install -r requirements.txt` rechaza
cualquier paquete alterado. Se generan con [uv](https://docs.astral.sh/uv/) en modo
*universal* (válido para Linux, Windows y macOS) y solo con versiones publicadas hace
al menos dos semanas (`--exclude-newer`), para no adoptar al momento una versión
recién publicada que pudiera estar comprometida:

```bash
uv pip compile requirements.in --universal --python-version 3.11 --exclude-newer <fecha> --generate-hashes -o requirements.txt
uv pip compile requirements-dev.in --universal --python-version 3.11 --exclude-newer <fecha> --generate-hashes -o requirements-dev.txt
```

[Dependabot](.github/dependabot.yml) revisa cada lunes las dependencias de pip, npm
y las propias GitHub Actions, esperando 7 días antes de proponer una versión nueva, y
abre pull requests que pasan por toda la CI antes de poder fusionarse.

## Notas de diseño

- **Concurrencia:** el almacén usa un `threading.Lock` para evitar carreras entre
  peticiones simultáneas (p. ej. dos compras del mismo stock).
- **Validación:** Pydantic rechaza datos inválidos con `422`.
- **Persistencia:** al ser en memoria, basta con sustituir las funciones de
  `app/store.py` por llamadas a una base de datos manteniendo la misma interfaz.
- **Escalado a producción:** fija `SECRET_KEY`, usa HTTPS, restringe `CORS_ORIGINS`,
  sustituye el almacén en memoria por una base de datos y guarda los refresh tokens
  (y sus revocaciones) también en esa base de datos.

## Documentación adicional

- [Estudio comparativo del coste de explotación](docs/estudio-comparativo-costes.md):
  comparativa de Render, AWS, Azure y Google Cloud para este proyecto (escenarios,
  precios unitarios verificados, costes ocultos y recomendación).