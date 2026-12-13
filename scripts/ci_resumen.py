"""Genera tablas Markdown para el resumen de las ejecuciones de GitHub Actions.

Uso:
    python scripts/ci_resumen.py junit "Título" informe.xml [otro.xml ...]
    python scripts/ci_resumen.py cobertura-js "Título" frontend/coverage/coverage-summary.json

Escribe en la salida estándar; en CI se redirige a "$GITHUB_STEP_SUMMARY".
Solo usa la biblioteca estándar.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET  # noqa: S405 (informes generados por nuestros propios tests)
from pathlib import Path


def resumen_junit(titulo: str, ficheros: list[str]) -> str:
    total = fallos = errores = omitidos = 0
    tiempo = 0.0
    fallidos: list[str] = []
    for fichero in ficheros:
        if not Path(fichero).is_file():
            continue
        raiz = ET.parse(fichero).getroot()  # noqa: S314
        suites = [raiz] if raiz.tag == "testsuite" else raiz.findall("testsuite")
        for suite in suites:
            for caso in suite.iter("testcase"):
                total += 1
                tiempo += float(caso.get("time") or 0)
                if caso.find("skipped") is not None:
                    omitidos += 1
                elif caso.find("failure") is not None or caso.find("error") is not None:
                    if caso.find("failure") is not None:
                        fallos += 1
                    else:
                        errores += 1
                    fallidos.append(f"{caso.get('classname', '')}::{caso.get('name', '')}")

    if total == 0:
        return f"## ⚠️ {titulo}\n\nNo se encontraron resultados de tests.\n"

    pasados = total - fallos - errores - omitidos
    icono = "✅" if not (fallos or errores) else "❌"
    lineas = [
        f"## {icono} {titulo}",
        "",
        "| Total | ✅ Pasan | ❌ Fallan | 💥 Errores | ⏭️ Omitidos | Tiempo |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {total} | {pasados} | {fallos} | {errores} | {omitidos} | {tiempo:.1f} s |",
    ]
    if fallidos:
        lineas += ["", "**Tests que fallan:**", ""] + [f"- `{n}`" for n in fallidos[:50]]
    return "\n".join(lineas) + "\n"


def resumen_cobertura_js(titulo: str, fichero: str) -> str:
    datos = json.loads(Path(fichero).read_text(encoding="utf-8"))
    total = datos["total"]
    lineas = [f"## {titulo}", "", "| Métrica | Cubierto | Total | % |", "| --- | ---: | ---: | ---: |"]
    for clave, nombre in (("lines", "Líneas"), ("statements", "Sentencias"), ("functions", "Funciones"), ("branches", "Ramas")):
        m = total[clave]
        lineas.append(f"| {nombre} | {m['covered']} | {m['total']} | {m['pct']} % |")
    return "\n".join(lineas) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    modo, titulo, *ficheros = argv
    if modo == "junit":
        print(resumen_junit(titulo, ficheros))
    elif modo == "cobertura-js":
        print(resumen_cobertura_js(titulo, ficheros[0]))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
