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
    --max-p95-ms 1000       umbral de latencia p95 de las cargas de lectura
    --max-error-rate 0.01   proporción máxima de errores en las cargas de lectura
    --report-json FICHERO   guarda las métricas en JSON (para CI / histórico)
    --report-md FICHERO     guarda un resumen en Markdown (resumen de GitHub Actions)

Criterios de aceptación (el script sale con código 1 si alguno falla):
- Ninguna respuesta 5xx en ningún escenario.
- Cargas de lectura: p95 <= --max-p95-ms y tasa de error <= --max-error-rate.
- Abusos (login inválido, payload grande, body inválido) rechazados con 4xx.
- El servicio sigue respondiendo 200 en /salud tras la carga.
El rate limiting (429) se informa como observación, no hace fallar el script.
"""

from __future__ import annotations

import argparse
import contextlib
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
        "max_p95_ms": 1000,
        "max_error_rate": 0.01,
    },
    "prod": {
        "base_url": "https://pps-autenticacion.onrender.com",
        "origin": "https://pabloostenero.github.io",
        "concurrency": 5,   # conservador para Render Free
        "requests": 40,
        "timeout": 30,
        "burst": 15,
        "max_p95_ms": 5000,  # Render Free: red pública + cold start
        "max_error_rate": 0.05,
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

    @property
    def error_rate(self) -> float:
        return len(self.errors) / len(self.results) if self.results else 0.0

    def to_dict(self) -> dict:
        vals = [r.elapsed_ms for r in self.results]
        return {
            "escenario": self.name,
            "total": len(self.results),
            "errores": len(self.errors),
            "errores_5xx": len(self.server_errors),
            "tasa_error": round(self.error_rate, 4),
            "estados": {str(k): v for k, v in self.statuses.items()},
            "latencia_ms": {
                "media": round(statistics.mean(vals), 1) if vals else 0,
                "p50": round(self.percentile(50), 1),
                "p95": round(self.percentile(95), 1),
                "p99": round(self.percentile(99), 1),
                "max": round(max(vals), 1) if vals else 0,
            },
        }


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
        with contextlib.suppress(OSError):
            e.read()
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
    parser.add_argument("--max-p95-ms", type=float, help="Umbral p95 (ms) de las cargas de lectura")
    parser.add_argument("--max-error-rate", type=float, help="Tasa de error máxima (0-1) de las cargas de lectura")
    parser.add_argument("--report-json", help="Fichero donde guardar las métricas en JSON")
    parser.add_argument("--report-md", help="Fichero donde guardar el resumen en Markdown")
    args = parser.parse_args()

    cfg = PROFILES[args.profile].copy()
    if args.base_url:
        cfg["base_url"] = args.base_url
    if args.origin:
        cfg["origin"] = args.origin
    for k in ["concurrency", "requests", "timeout", "burst", "max_p95_ms", "max_error_rate"]:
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
    for s in summaries:
        s.report()

    # Evaluaciones anti-DDoS / robustez
    print("\n== Evaluación anti-DDoS / robustez ==")
    login_bad = next(s for s in summaries if "login inválido" in s.name)
    big_payload = next(s for s in summaries if "payload grande" in s.name)
    invalid_body = next(s for s in summaries if "body inválido" in s.name)

    lecturas = summaries[:2]  # GET /salud y GET /videojuegos
    max_p95, max_err = cfg["max_p95_ms"], cfg["max_error_rate"]

    # (nombre, superado, bloqueante)
    checks: list[tuple[str, bool, bool]] = []
    checks.append(("Ninguna respuesta 5xx en ningún escenario", not any(s.server_errors for s in summaries), True))
    for s in lecturas:
        checks.append((f"{s.name}: p95 {s.percentile(95):.0f} ms <= {max_p95:.0f} ms", s.percentile(95) <= max_p95, True))
        checks.append((f"{s.name}: tasa de error {s.error_rate:.2%} <= {max_err:.2%}", s.error_rate <= max_err, True))
    checks.append(("Login inválido responde 4xx/429 (no 2xx)",
                   all(400 <= r.status < 500 for r in login_bad.results if r.status), True))
    checks.append(("Payload grande rechazado/controlado (4xx/429)",
                   all(400 <= r.status < 500 for r in big_payload.results if r.status), True))
    checks.append(("Body inválido rechazado (4xx)",
                   all(400 <= r.status < 500 for r in invalid_body.results if r.status), True))
    checks.append(("Servicio disponible tras la carga", all(r.status == 200 for r in recovery), True))
    rate_limited = any(r.status == 429 for s in summaries for r in s.results)
    checks.append(("Rate limiting 429 observado (recomendado; observación, no bloquea)", rate_limited, False))

    for name, passed, bloqueante in checks:
        mark = "OK" if passed else ("FALLO" if bloqueante else "OBS")
        print(f" [{mark}] {name}")

    if not rate_limited:
        print("\nNota: no se observó HTTP 429. La app no implementa rate limiting explícito;")
        print("para producción se recomienda añadir limitación de tasa (p. ej. slowapi/nginx/WAF/CDN).")

    fallos = [name for name, passed, bloqueante in checks if bloqueante and not passed]
    _escribir_informes(args, cfg, summaries, checks, fallos)

    if fallos:
        print(f"\nRESULTADO: FALLO - {len(fallos)} criterio(s) no superado(s): {fallos}")
        raise SystemExit(1)

    print("\nRESULTADO: OK - todos los criterios de aceptación superados.")


def _escribir_informes(args, cfg: dict, summaries: list[Summary], checks, fallos: list[str]) -> None:
    datos = {
        "perfil": args.profile,
        "base_url": cfg["base_url"],
        "configuracion": {k: cfg[k] for k in ("concurrency", "requests", "burst", "timeout", "max_p95_ms", "max_error_rate")},
        "resultado": "FALLO" if fallos else "OK",
        "criterios": [{"criterio": n, "superado": p, "bloqueante": b} for n, p, b in checks],
        "escenarios": [s.to_dict() for s in summaries],
    }
    if args.report_json:
        os.makedirs(os.path.dirname(args.report_json) or ".", exist_ok=True)
        with open(args.report_json, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)

    if args.report_md:
        icono = "✅" if not fallos else "❌"
        lineas = [
            f"## {icono} Test de estrés / anti-DDoS ({args.profile})",
            "",
            f"Concurrencia **{cfg['concurrency']}**, **{cfg['requests']}** peticiones por carga de lectura, "
            f"ráfagas de **{cfg['burst']}**. Umbrales: p95 ≤ **{cfg['max_p95_ms']:.0f} ms**, "
            f"errores ≤ **{cfg['max_error_rate']:.0%}**.",
            "",
            "| Escenario | Peticiones | Errores | 5xx | p50 ms | p95 ms | p99 ms | Máx ms |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for s in datos["escenarios"]:
            lat = s["latencia_ms"]
            lineas.append(
                f"| {s['escenario']} | {s['total']} | {s['errores']} | {s['errores_5xx']} | "
                f"{lat['p50']} | {lat['p95']} | {lat['p99']} | {lat['max']} |"
            )
        lineas += ["", "| Criterio | Resultado |", "| --- | --- |"]
        for c in datos["criterios"]:
            res = "✅" if c["superado"] else ("❌" if c["bloqueante"] else "⚠️ observación")
            lineas.append(f"| {c['criterio']} | {res} |")
        os.makedirs(os.path.dirname(args.report_md) or ".", exist_ok=True)
        with open(args.report_md, "w", encoding="utf-8") as f:
            f.write("\n".join(lineas) + "\n")


if __name__ == "__main__":
    main()
