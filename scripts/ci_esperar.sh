#!/usr/bin/env bash
# Espera a que una URL responda 2xx (para arrancar servicios en CI).
# Uso: bash scripts/ci_esperar.sh URL [segundos] [log_a_mostrar_si_falla ...]
set -u
url="$1"; espera="${2:-30}"; shift 2 || shift $#
for _ in $(seq 1 "$espera"); do
  if curl -fs -o /dev/null "$url"; then
    echo "Listo: $url"
    exit 0
  fi
  sleep 1
done
echo "::error::$url no respondió en ${espera}s"
for log in "$@"; do echo "--- $log"; cat "$log" 2>/dev/null; done
exit 1
