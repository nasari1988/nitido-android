#!/usr/bin/env python3
"""Nítido Entrenador: abre la ventana dentro del entorno virtual.

La primera vez prepara todo con:   bash instalar.sh
Después:                           python3 nitido_entrenador.py   (o el acceso del menú)
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from nitido import instalar, rutas  # noqa: E402  (solo biblioteca estándar)


def avisar(texto):
    print(f"[Nítido] {texto}", flush=True)
    if not sys.stdout.isatty() and shutil.which("notify-send"):  # abierto desde el menú, sin terminal
        subprocess.run(["notify-send", "Nítido Entrenador", texto], check=False)


def main():
    if Path(sys.prefix).resolve() != rutas.VENV.resolve():
        if not rutas.VENV_PY.exists() or not instalar.leer_marca():
            avisar(f"Falta preparar el Entrenador. En una terminal, dentro de {AQUI}, corre:  bash instalar.sh")
            sys.exit(1)
        if not instalar.marca_vigente():
            avisar("Cambiaron las dependencias. Vuelve a correr:  bash instalar.sh")
            sys.exit(1)
        os.execv(str(rutas.VENV_PY), [str(rutas.VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]])
    from nitido.app import main as abrir
    sys.exit(abrir(sys.argv))


if __name__ == "__main__":
    main()
