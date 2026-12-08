"""Proyectos: cada uno es una carpeta en proyectos/ con su proyecto.json.
Guarda las rutas a tus carpetas; tus fotos no se copian ni se mueven."""
import json
import re
import shutil
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import rutas

CARPETA = rutas.RAIZ / "proyectos"


def _carpeta_para(nombre):
    s = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "proyecto"
    destino, n = CARPETA / s, 2
    while destino.exists():
        destino, n = CARPETA / f"{s}-{n}", n + 1
    return destino


@dataclass
class Proyecto:
    nombre: str
    carpeta_antes: str = ""
    carpeta_despues: str = ""
    carpeta_prueba: str = ""
    aumentos: dict = field(default_factory=lambda: {"espejo": True, "giros": True})
    # proyectos nuevos: lo recomendado de tu proyecto anterior (🌀 por etapas) partiendo del modelo existente
    entreno: dict = field(default_factory=lambda: {"tipo": "deformacion", "lado": 512, "vueltas": 150, "lote": 1,
                                                   "base": 64, "receta": 2, "partida": "existente", "etapas": True})
    parejas: dict = field(default_factory=dict)  # «antes» → «después» elegido a mano
    similitud_min: int = 85  # para emparejar por contenido cuando los nombres no coinciden
    paso: int = 1
    creado: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M"))
    ruta: Path = field(default=None, compare=False, repr=False)

    def guardar(self):
        self.ruta.mkdir(parents=True, exist_ok=True)
        datos = {k: v for k, v in asdict(self).items() if k != "ruta"}
        tmp = self.ruta / "proyecto.json.tmp"
        tmp.write_text(json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.ruta / "proyecto.json")
        cfg = rutas.leer_config()
        cfg["ultimo_proyecto"] = self.ruta.name
        rutas.guardar_config(cfg)


def crear(nombre):
    p = Proyecto(nombre=nombre.strip() or "Mi edición", ruta=_carpeta_para(nombre))
    p.guardar()
    return p


def abrir(ruta):
    ruta = Path(ruta)
    datos = json.loads((ruta / "proyecto.json").read_text(encoding="utf-8"))
    conocidos = Proyecto.__dataclass_fields__.keys()
    p = Proyecto(**{k: v for k, v in datos.items() if k in conocidos and k != "ruta"}, ruta=ruta)
    en = p.entreno
    if en.get("tipo") == "transformacion" and en.get("receta") != 2:
        # la transformación ahora es el pix2pix de tu proyecto anterior: tamaño 64, lote 1, al menos 200 vueltas
        en.update(base=64, lote=1, vueltas=max(200, int(en.get("vueltas", 200))), receta=2)
    return p


def listar():
    """Proyectos, el más reciente primero."""
    if not CARPETA.is_dir():
        return []
    salida = []
    for d in CARPETA.iterdir():
        if (d / "proyecto.json").is_file():
            try:
                salida.append(abrir(d))
            except (OSError, ValueError, TypeError):
                pass
    salida.sort(key=lambda p: (p.ruta / "proyecto.json").stat().st_mtime, reverse=True)
    return salida


def ultimo():
    nombre = rutas.leer_config().get("ultimo_proyecto")
    if nombre and (CARPETA / nombre / "proyecto.json").is_file():
        try:
            return abrir(CARPETA / nombre)
        except (OSError, ValueError, TypeError):
            pass
    todos = listar()
    return todos[0] if todos else None


def duplicar(p):
    nuevo = Proyecto(**{k: v for k, v in asdict(p).items() if k not in ("ruta", "creado", "nombre")},
                     nombre=p.nombre + " (copia)")
    nuevo.ruta = _carpeta_para(nuevo.nombre)
    nuevo.guardar()
    return nuevo


def renombrar(p, nombre):
    p.nombre = nombre.strip() or p.nombre
    p.guardar()


def borrar(p):
    """Borra la carpeta del proyecto (no toca tus fotos originales)."""
    shutil.rmtree(p.ruta, ignore_errors=True)
