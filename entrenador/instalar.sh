#!/usr/bin/env bash
# Prepara el Nítido Entrenador. Se corre una vez (y de nuevo si cambia requisitos.txt):
#   bash instalar.sh          instala con la tarjeta NVIDIA si el driver responde
#   bash instalar.sh --cpu    instala solo para procesador
# Crea .venv aquí mismo, instala PyTorch con la CUDA que acepte tu driver y lo demás con
# versiones fijas, revisa que PyTorch vea la GTX 1650 y crea el acceso en el menú de aplicaciones.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
mkdir -p registros
LOG="registros/instalar-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

decir() { printf '\n== %s\n' "$*"; }
falla() { printf '\n✕ %s\n  Registro: %s\n' "$*" "$LOG"; exit 1; }

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null || falla "No encontré python3."
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
  || falla "Necesito Python 3.10 o más nuevo; tienes $("$PY" -V 2>&1)."

decir "Sistema"
"$PY" -V
grep -m1 PRETTY_NAME /etc/os-release 2>/dev/null | cut -d= -f2 | tr -d '"' || true
df -h . | tail -1 | awk '{print "Espacio libre aquí: " $4 " (se necesitan unos 6 GB)"}'

decir "Entorno virtual (.venv)"
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
  rm -rf .venv
  if ! "$PY" -m venv .venv; then
    rm -rf .venv
    V=$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    falla "Falta el módulo venv. Instálalo con:  sudo apt install python$V-venv   y vuelve a correr: bash instalar.sh"
  fi
  echo "Creado en $(pwd)/.venv"
else
  echo "Ya existe; lo actualizo."
fi
VPY=.venv/bin/python
"$VPY" -m pip install -q --disable-pip-version-check "$(grep -E '^pip==' requisitos.txt)"

decir "Tarjeta NVIDIA"
CUDA=""
if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
  CUDA=$(nvidia-smi | sed -n 's/.*CUDA Version: *\([0-9.]*\).*/\1/p' | head -1)
  echo "CUDA que acepta el driver: ${CUDA:-desconocida}"
else
  echo "nvidia-smi no responde: instalo PyTorch para procesador."
fi
if command -v system76-power >/dev/null; then
  echo "Modo de gráficos: $(system76-power graphics 2>/dev/null || echo 'no se pudo leer')"
fi
if [ "${1:-}" = "--cpu" ]; then
  CUDA=""
  echo "Pediste --cpu: instalo PyTorch para procesador."
fi
read -r IDX TORCH TV < <("$VPY" -c 'import sys; from nitido import instalar as i; print(i.elegir_indice(sys.argv[1] or None), i.TORCH, i.TORCHVISION)' "$CUDA")

decir "PyTorch $TORCH ($IDX): la descarga puede pesar 2–3 GB"
"$VPY" -m pip install --disable-pip-version-check "torch==$TORCH" "torchvision==$TV" \
  --index-url "https://download.pytorch.org/whl/$IDX" \
  || falla "No se pudo instalar PyTorch. Revisa tu conexión y vuelve a correr: bash instalar.sh"

decir "Lo demás (requisitos.txt)"
"$VPY" -m pip install --disable-pip-version-check -r requisitos.txt \
  || falla "No se pudieron instalar las dependencias. Revisa tu conexión y vuelve a correr: bash instalar.sh"

decir "¿PyTorch ve la GTX 1650?"
"$VPY" -m nitido.revisar "$IDX"

decir "Acceso en el menú de aplicaciones"
"$VPY" -c 'from nitido import acceso; print("Creado:", acceso.crear_acceso())'

if [ "${XDG_SESSION_TYPE:-}" != "wayland" ] && ! ldconfig -p 2>/dev/null | grep -q 'libxcb-cursor.so.0'; then
  echo
  echo "Aviso: falta libxcb-cursor0, que Qt necesita en sesiones X11. Instálala con:"
  echo "  sudo apt install libxcb-cursor0"
fi

decir "Listo"
echo "Abre «Nítido Entrenador» desde el menú de aplicaciones, o con: python3 nitido_entrenador.py"
echo "Registro: $LOG"
