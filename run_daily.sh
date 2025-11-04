#!/usr/bin/env bash
set -euo pipefail

export HOME=/home/azureuser
export PYTHONUNBUFFERED=1

WORKDIR="/home/azureuser/safetti"
VENV_PY="$WORKDIR/venv/bin/python"
RUNNER="$WORKDIR/run_jobs_load.py"
ENV_FILE="$WORKDIR/.env"
LOG_DIR="$WORKDIR/logs"
LOCK_FILE="/tmp/safetti.run.lock"

mkdir -p "$LOG_DIR"
ts="$(date +'%Y-%m-%d_%H-%M-%S')"
LOG_FILE="$LOG_DIR/run_${ts}.log"

# Loggea todo desde aquí
exec >>"$LOG_FILE" 2>&1
echo "[INFO] Inicio: $(date '+%F %T')"
echo "[INFO] WORKDIR=$WORKDIR"
echo "[INFO] VENV_PY=$VENV_PY"
echo "[INFO] RUNNER=$RUNNER"

# Sanity checks
[[ -x "$VENV_PY" ]] || { echo "[ERROR] No existe el Python del venv: $VENV_PY"; exit 127; }
[[ -f "$RUNNER"  ]] || { echo "[ERROR] No existe el runner: $RUNNER"; exit 127; }
[[ -f "$WORKDIR/jobs.yaml" ]] || echo "[WARN] jobs.yaml no visible en $WORKDIR (igual el runner usa otra ruta)"


# Carga variables si existe .env
set -a
[[ -f "$ENV_FILE" ]] && source "$ENV_FILE"
set +a

# Cambia al repo correcto para que jobs.yaml se resuelva relativo
cd "$WORKDIR"

# Heartbeat cada 30s para saber que NO murió el wrapper
( while :; do echo "[HB] $(date '+%F %T')"; sleep 30; done ) &
HB_PID=$!

# Ejecuta sin buffer y con lock
/usr/bin/flock -n "$LOCK_FILE" stdbuf -oL -eL "$VENV_PY" "$RUNNER" --skip "telas_en_bodega, Cuentas por pagar Internacionales"
code=$?

# Apaga heartbeat
kill "$HB_PID" 2>/dev/null || true

# Resultado visible
if [[ $code -eq 0 ]]; then
  echo "[OK] Safetti ETL completo $(date '+%F %T')"
else
  echo "[FAIL] Safetti ETL falló $(date '+%F %T') code=$code"
fi
echo "[INFO] Fin: $(date '+%F %T') Exit code: $code"
exit $code