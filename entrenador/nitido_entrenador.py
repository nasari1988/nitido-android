#!/usr/bin/env python3
"""Nítido Entrenador: el único archivo de arranque.

    python3 nitido_entrenador.py               abre el Entrenador
    python3 nitido_entrenador.py --reinstalar  vuelve a preparar todo

La primera vez crea el entorno virtual (.venv) dentro de esta carpeta, instala PySide6
y se vuelve a abrir dentro del venv; la ventana «Preparando el Entrenador» instala lo demás.
Las siguientes veces abre directo. Aquí solo se usa lo que trae Python.
"""
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from nitido import rutas, sistema  # noqa: E402  (solo biblioteca estándar)

PYTHON_MINIMO = (3, 10)


def decir(texto):
    print(f"[Nítido] {texto}", flush=True)


def en_el_venv():
    return Path(sys.prefix).resolve() == rutas.VENV.resolve()


def correr(cmd):
    decir("$ " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd]).returncode == 0


def pip_disponible():
    return subprocess.run([str(rutas.VENV_PY), "-m", "pip", "--version"],
                          capture_output=True).returncode == 0


def crear_venv():
    decir(f"Creando el entorno virtual en {rutas.VENV} (solo la primera vez)…")
    r = subprocess.run([sys.executable, "-m", "venv", str(rutas.VENV)], capture_output=True, text=True)
    if r.returncode == 0 and pip_disponible():
        return
    # Ubuntu y Pop!_OS a veces traen Python sin ensurepip (paquete python3-venv): sin pip, y pip aparte
    decir("Este Python no trae ensurepip: creo el entorno sin pip y descargo pip aparte.")
    shutil.rmtree(rutas.VENV, ignore_errors=True)
    r = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(rutas.VENV)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        v = f"{sys.version_info.major}.{sys.version_info.minor}"
        decir("No pude crear el entorno virtual:\n" + r.stderr.strip())
        decir(f"Instala el módulo venv con:  sudo apt install python{v}-venv   y vuelve a abrir el Entrenador.")
        sys.exit(1)
    get_pip = rutas.VENV / "get-pip.py"
    try:
        urllib.request.urlretrieve("https://bootstrap.pypa.io/get-pip.py", get_pip)
    except OSError as e:
        decir(f"No pude descargar pip ({e}). Revisa tu conexión a internet y vuelve a intentar.")
        shutil.rmtree(rutas.VENV, ignore_errors=True)
        sys.exit(1)
    if not correr([rutas.VENV_PY, get_pip, "--quiet"]):
        decir("Falló la instalación de pip dentro del entorno virtual.")
        shutil.rmtree(rutas.VENV, ignore_errors=True)
        sys.exit(1)
    get_pip.unlink(missing_ok=True)


def pyside_instalado():
    return subprocess.run([str(rutas.VENV_PY), "-c", "import PySide6.QtWidgets"],
                          capture_output=True).returncode == 0


def instalar_pyside():
    pin = rutas.pin_de("PySide6")
    decir(f"Instalando {pin} para poder mostrar la ventana…")
    ok = correr([rutas.VENV_PY, "-m", "pip", "install", "--disable-pip-version-check", rutas.pin_de("pip")])
    ok = ok and correr([rutas.VENV_PY, "-m", "pip", "install", "--disable-pip-version-check", pin])
    if not ok:
        decir("No se pudo instalar PySide6. Revisa tu conexión y vuelve a abrir el Entrenador.")
        sys.exit(1)


def preparar_y_saltar_al_venv():
    if sys.version_info < PYTHON_MINIMO:
        decir(f"Necesito Python {PYTHON_MINIMO[0]}.{PYTHON_MINIMO[1]} o más nuevo; este es {sys.version.split()[0]}.")
        sys.exit(1)
    if "--reinstalar" in sys.argv and rutas.MARCA.exists():
        rutas.MARCA.unlink()
    if not rutas.VENV_PY.exists() or not pip_disponible():
        crear_venv()
    if not pyside_instalado():
        instalar_pyside()
    if sistema.falta_xcb_cursor():
        decir("Aviso: falta la librería libxcb-cursor0, que Qt necesita en sesiones X11.")
        decir("Si la ventana no abre, instálala con:  sudo apt install libxcb-cursor0")
    decir("Abriendo dentro del entorno virtual…")
    os.execv(str(rutas.VENV_PY), [str(rutas.VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]])


def main():
    if not en_el_venv():
        preparar_y_saltar_al_venv()
        return
    if not pyside_instalado():  # venv dañado o a medias
        instalar_pyside()
    from nitido.app import main as abrir
    sys.exit(abrir(sys.argv))


if __name__ == "__main__":
    main()
