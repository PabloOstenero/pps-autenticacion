"""Pruebas de estrés y comprobaciones anti-DDoS básicas para Pixel Vault.

Qué es:
- Un test de estrés somete la aplicación a muchas peticiones concurrentes para
  observar latencia, errores y disponibilidad bajo carga.
- Las comprobaciones anti-DDoS de este script simulan patrones abusivos sencillos
  (ráfagas, payloads grandes, credenciales inválidas repetidas) y verifican que la
  API responde de forma controlada (4xx/401/422) y no con fallos 5xx ni caídas.

IMPORTANTE:
- Por defecto apunta a LOCAL. Para producción hay que pasar --profile prod y
  establecer ALLOW_STRESS_PROD=1.
- Producción (Render Free) es un entorno compartido y con cold start: usa cargas
  conservadoras. Este script NO pretende tumbar el servicio.

Uso:
    python tests/stress/stress_test.py --profile local
    ALLOW_STRESS_PROD=1 python tests/stress/stress_test.py --profile prod

Opciones útiles:
    --profile local|prod
    --base-url http://127.0.0.1:8000
    --concurrency 10
    --requests 100
    --timeout 15
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field


PROFILES = {
    "local": {
        "base_url": "http://127.0.0.1:8000",
        "origin": "http://localhost:5173",
        "concurrency": 20,
        "requests": 200,
        "timeout": 10,
        "burst": 60,
    },
    "prod": {
        "base_url": "https://pps-autenticacion.onrender.com",
        "origin": "https://pabloostenero.github.io",
        "concurrency": 5,   # conservador para Render Free
        "requests": 40,
        "timeout": 30,
        "burst": 15,
    },
}


@dataclass
class Result:
    ok: bool
    status: int
    elapsed_ms: float
    error: str = ""
    name: str = ""


@dataclass
class Summary:
    name: str
    results: list[Result] = field(default_factory=list)

    def add(self, r: Result):
        self.results.append(r)

    @property
    def statuses(self):
        out: dict[int, int] = {}
        for r in self.results:
            out[r.status] = out.get(r.status, 0) + 1
        return dict(sorted(out.items()))

    @property
    def errors(self):
        return [r for r in self.results if not r.ok]

    @property
    def server_errors(self):
        return [r for r in self.results if 500 <= r.status < 600]

    def percentile(self, p: float):
        vals = sorted(r.elapsed_ms for r in self.results)
        if not vals:
            return 0.0
        k = (len(vals) - 1) * p / 100
        f = int(k)
        c = min(f + 1, len(vals) - 1)
        return vals[f] + (vals[c] - vals[f]) * (k - f)

    def report(self):
        vals = [r.elapsed_ms for r in self.results]
        avg = statistics.mean(vals) if vals else 0
        mx = max(vals) if vals else 0
        print(f"\n== {self.name} ==")
        print(f"Total: {len(self.results)} | OK: {len(self.results)-len(self.errors)} | Errores: {len(self.errors)} | 5xx: {len(self.server_errors)}")
        print(f"Estados: {self.statuses}")
        print(f"Latencia ms: avg={avg:.1f} p50={self.percentile(50):.1f} p95={self.percentile(95):.1f} p99={self.percentile(99):.1f} max={mx:.1f}")
        if self.server_errors:
            print("  ALERTA: se observaron respuestas 5xx")
        return len(self.server_errors) == 0


def do_request(base_url: str, method: str, path: str, *, body=None, headers=None, timeout=10, name="", ok_statuses=None):
    """Hace una petición HTTP y devuelve Result.

    ok_statuses: iterable de códigos considerados correctos. Si es None, 2xx/3xx son OK.
    Para pruebas anti-abuso se puede pasar range(400,500).
    """
    url = base_url.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    h = {"Accept": "application/json"}
    if body is not None:
        h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            elapsed = (time.perf_counter() - t0) * 1000
            ok = resp.status in ok_statuses if ok_statuses is not None else 200 <= resp.status < 400
            return Result(ok=ok, status=resp.status, elapsed_ms=elapsed, name=name)
    except urllib.error.HTTPError as e:
        elapsed = (time.perf_counter() - t0) * 1000
        try:
            e.read()
        except Exception:
            pass
        ok = e.code in ok_statuses if ok_statuses is not None else False
        return Result(ok=ok, status=e.code, elapsed_ms=elapsed, error=str(e), name=name)
    except Exception as e:  # noqa: BLE001
        elapsed = (time.perf_counter() - t0) * 1000
        return Result(ok=False, status=0, elapsed_ms=elapsed, error=str(e), name=name)


def warmup(base_url: str, timeout: int):
    print(f"Calentando {base_url} ...")
    for i in range(5):
        r = do_request(base_url, "GET", "/salud", timeout=timeout, name="warmup")
        print(f"  warmup {i+1}: status={r.status} {r.elapsed_ms:.0f}ms {r.error}")
        if r.status == 200:
            return True
        time.sleep(2)
    return False


def run_concurrent(name: str, total: int, concurrency: int, fn):
    summary = Summary(name)
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = [ex.submit(fn, i) for i in range(total)]
        for fut in as_completed(futures):
            r = fut.result()
            with lock:
                summary.add(r)
    return summary


def check_health(base_url: str, timeout: int):
    r = do_request(base_url, "GET", "/salud", timeout=timeout, name="health")
    return r


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=PROFILES.keys(), default="local")
    parser.add_argument("--base-url")
    parser.add_argument("--origin", help="Origin para preflight CORS (por defecto según perfil)")
    parser.add_argument("--concurrency", type=int)
    parser.add_argument("--requests", type=int)
    parser.add_argument("--timeout", type=int)
    parser.add_argument("--burst", type=int)
    args = parser.parse_args()

    cfg = PROFILES[args.profile].copy()
    if args.base_url:
        cfg["base_url"] = args.base_url
    if args.origin:
        cfg["origin"] = args.origin
    for k in ["concurrency", "requests", "timeout", "burst"]:
        v = getattr(args, k)
        if v is not None:
            cfg[k] = v

    if args.profile == "prod" and os.getenv("ALLOW_STRESS_PROD") != "1":
        raise SystemExit(
            "Rechazado: para estrés en producción define ALLOW_STRESS_PROD=1 "
            "y usa cargas conservadoras. Ejemplo: ALLOW_STRESS_PROD=1 python tests/stress/stress_test.py --profile prod"
        )

    base = cfg["base_url"]
    print(f"Perfil: {args.profile} | base={base} | concurrency={cfg['concurrency']} | requests={cfg['requests']} | burst={cfg['burst']}")

    if not warmup(base, cfg["timeout"]):
        print("AVISO: el servicio no respondió 200 en warmup; se continúa, pero los resultados pueden estar sesgados.")

    summaries = []

    # 1) Carga de lectura: endpoint barato /salud
    summaries.append(run_concurrent(
        "GET /salud (lectura ligera)",
        cfg["requests"], cfg["concurrency"],
        lambda i: do_request(base, "GET", "/salud", timeout=cfg["timeout"], name="salud"),
    ))

    # 2) Carga de lectura: catálogo (más realista)
    summaries.append(run_concurrent(
        "GET /videojuegos (catálogo público)",
        cfg["requests"], cfg["concurrency"],
        lambda i: do_request(base, "GET", "/videojuegos?orden=titulo", timeout=cfg["timeout"], name="catalogo"),
    ))

    # 3) Ráfaga anti-DDoS: muchos logins inválidos (simula credential stuffing / fuerza bruta)
    summaries.append(run_concurrent(
        "POST /auth/login inválido (ráfaga anti fuerza bruta)",
        cfg["burst"], min(cfg["concurrency"], cfg["burst"]),
        lambda i: do_request(
            base, "POST", "/auth/login",
            body={"username": f"noexiste{i}", "password": "badpass123"},
            timeout=cfg["timeout"], name="login-bad",
            ok_statuses={400, 401, 422, 429},
        ),
    ))

    # 4) Payload grande: el servidor debe rechazar/controlar, no caer
    big = "A" * 200_000
    summaries.append(run_concurrent(
        "POST /auth/registro payload grande (robustez)",
        min(10, cfg["burst"]), min(5, cfg["concurrency"]),
        lambda i: do_request(
            base, "POST", "/auth/registro",
            body={"username": f"big{i}", "password": big},
            timeout=cfg["timeout"], name="big-payload",
            ok_statuses={400, 413, 422, 429},
        ),
    ))

    # 5) JSON malformado / campos inválidos
    summaries.append(run_concurrent(
        "POST /auth/login body inválido (validación)",
        min(20, cfg["burst"]), min(5, cfg["concurrency"]),
        lambda i: do_request(
            base, "POST", "/auth/login",
            body={"username": "", "password": ""},
            timeout=cfg["timeout"], name="bad-body",
            ok_statuses={400, 401, 422, 429},
        ),
    ))

    # 6) Preflight CORS bajo carga pequeña (comprobación de navegador/seguridad)
    summaries.append(run_concurrent(
        "OPTIONS /auth/login (preflight CORS)",
        min(20, cfg["burst"]), min(5, cfg["concurrency"]),
        lambda i: do_request(
            base, "OPTIONS", "/auth/login",
            headers={
                "Origin": cfg["origin"],
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,authorization",
            },
            timeout=cfg["timeout"], name="cors",
            ok_statuses={200, 204},
        ),
    ))

    # 7) Disponibilidad tras la carga
    time.sleep(1)
    recovery = [check_health(base, cfg["timeout"]) for _ in range(5)]
    rec_summary = Summary("Recuperación post-carga GET /salud x5")
    for r in recovery:
        rec_summary.add(r)
    summaries.append(rec_summary)

    print("\n" + "=" * 60)
    print("RESUMEN")
    ok = True
    for s in summaries:
        ok = s.report() and ok

    # Evaluaciones anti-DDoS / robustez
    print("\n== Evaluación anti-DDoS / robustez ==")
    login_bad = next(s for s in summaries if "login inválido" in s.name)
    big_payload = next(s for s in summaries if "payload grande" in s.name)
    invalid_body = next(s for s in summaries if "body inválido" in s.name)

    checks = []
    checks.append(("Sin 5xx en login inválido", len(login_bad.server_errors) == 0))
    checks.append(("Login inválido responde 4xx/429 (no 2xx)", all(400 <= r.status < 500 for r in login_bad.results if r.status)))
    checks.append(("Sin 5xx en payload grande", len(big_payload.server_errors) == 0))
    checks.append(("Payload grande rechazado/controlado (4xx/429)", all(400 <= r.status < 500 for r in big_payload.results if r.status)))
    checks.append(("Sin 5xx en body inválido", len(invalid_body.server_errors) == 0))
    checks.append(("Servicio disponible tras carga", all(r.status == 200 for r in recovery)))
    rate_limited = any(r.status == 429 for s in summaries for r in s.results)
    checks.append(("Rate limiting 429 observado (recomendado, puede faltar)", rate_limited))

    for name, passed in checks:
        mark = "OK" if passed else "FALLO/OBS"
        print(f" [{mark}] {name}")

    if not rate_limited:
        print("\nNota: no se observó HTTP 429. La app no implementa rate limiting explícito;")
        print("para producción se recomienda añadir limitación de tasa (p. ej. slowapi/nginx/WAF/CDN).")

    if any(500 <= r.status < 600 for s in summaries for r in s.results):
        print("\nRESULTADO: FALLO - se detectaron errores 5xx bajo carga.")
        raise SystemExit(1)

    if not all(r.status == 200 for r in recovery):
        print("\nRESULTADO: FALLO - el servicio no se recuperó tras la carga.")
        raise SystemExit(1)

    print("\nRESULTADO: OK - sin 5xx y el servicio respondió tras la carga.")
    print("Revisa p95/p99 y 429 según el entorno; en producción usa cargas conservadoras.")


if __name__ == "__main__":
    main()
