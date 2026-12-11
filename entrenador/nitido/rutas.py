"""Rutas y configuración. Solo biblioteca estándar: lo usa también el arranque, antes del venv."""
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent          # carpeta entrenador/
VENV = RAIZ / ".venv"
VENV_PY = VENV / "bin" / "python"
MARCA = VENV / "nitido_listo.json"                     # el entorno quedó preparado
REQUISITOS = RAIZ / "requisitos.txt"
REGISTROS = RAIZ / "registros"
RECURSOS = Path(__file__).resolve().parent / "recursos"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "nitido-entrenador"
CONFIG = CONFIG_DIR / "config.json"
CONFIG_BASE = {"usar_cpu": False, "limite_gpu_c": 83, "limite_cpu_c": 90}


def pin_de(nombre):
    """La línea fija de requisitos.txt para un paquete, p. ej. 'PySide6==6.9.1'."""
    for linea in REQUISITOS.read_text(encoding="utf-8").splitlines():
        linea = linea.split("#")[0].strip()
        if linea.lower().startswith(nombre.lower() + "=="):
            return linea
    raise KeyError(f"{nombre} no está en {REQUISITOS.name}")


def leer_config():
    c = dict(CONFIG_BASE)
    try:
        c.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return c


def guardar_config(c):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONFIG)
