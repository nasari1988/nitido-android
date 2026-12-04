"""Acceso en el menú de aplicaciones de Pop!_OS (archivo .desktop del usuario, sin sudo)."""
import os
import sys
from pathlib import Path

from . import rutas

NOMBRE = "nitido-entrenador"


def _comillas(ruta):
    """Una ruta entre comillas según la especificación de .desktop."""
    s = str(ruta)
    for c in ("\\", '"', "`", "$"):
        s = s.replace(c, "\\" + c)
    return '"' + s.replace("%", "%%") + '"'


def carpeta_apps():
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "applications"


def crear_acceso():
    # el Python del sistema (no el del venv): así el acceso sigue sirviendo aunque se rehaga .venv
    python = getattr(sys, "_base_executable", None) or sys.executable
    script = rutas.RAIZ / "nitido_entrenador.py"
    destino = carpeta_apps() / f"{NOMBRE}.desktop"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        "Name=Nítido Entrenador\n"
        "Comment=Entrena tus modelos de foto para Nítido\n"
        f"Exec={_comillas(python)} {_comillas(script)}\n"
        f"Path={rutas.RAIZ}\n"
        f"Icon={rutas.RECURSOS / 'icono.svg'}\n"
        "Terminal=false\n"
        "Categories=Graphics;Photography;\n"
        f"StartupWMClass={NOMBRE}\n",
        encoding="utf-8",
    )
    destino.chmod(0o755)
    return destino
