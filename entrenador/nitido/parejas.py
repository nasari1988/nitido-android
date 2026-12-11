"""Encontrar la pareja de cada «antes» en la carpeta «después», en este orden:
  1. mismo nombre de archivo (sin importar mayúsculas ni extensión),
  2. pareja elegida a mano,
  3. nombre parecido: se ignora lo que suelen agregar los editores al exportar (-Editar, _edit, (1), copia…),
  4. por contenido: se compara la FORMA de las fotos (bordes y siluetas, no el color, que tu edición cambia)
     y se aceptan las que pasan la similitud mínima. Una a una: gana el par más parecido.
Las huellas de contenido se guardan en un caché, así mover el porcentaje vuelve a emparejar al instante."""
import json
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

EXTENSIONES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}
LADO_HUELLA = 48
# lo que los editores suelen agregar al final del nombre al exportar (uno a la vez, desde el final)
SUFIJO = re.compile(r"(?:[\s_.\-]*(?:editar|editado|editada|edit|edited|enhanced|mejorada|retocada|final|copia|copy|"
                    r"export|exportada)|[\s_]*\(\d+\)|-\d{1,2})$", re.IGNORECASE)


def listar(carpeta):
    if not carpeta or not Path(carpeta).is_dir():
        return []
    return [f for f in sorted(Path(carpeta).iterdir()) if f.is_file() and f.suffix.lower() in EXTENSIONES]


def variantes_nombre(ruta, maximo=3):
    """IMG_0412-Editar (1).jpg → ['img_0412-editar (1)', 'img_0412-editar', 'img_0412']"""
    s = Path(ruta).stem.lower().strip()
    salida = [s]
    for _ in range(maximo):
        n = SUFIJO.sub("", s).strip()
        if not n or n == s:
            break
        salida.append(n)
        s = n
    return salida


# ---------- huellas de contenido ----------
def huella(ruta):
    """Vector de la forma de la foto: bordes de la versión en grises, igualada y reducida a 48×48."""
    with Image.open(ruta) as im:
        if im.format == "JPEG":
            im.draft("L", (256, 256))
        im = ImageOps.exif_transpose(im).convert("L")
        im.thumbnail((256, 256))
        g = np.asarray(im)
    aspecto = g.shape[1] / g.shape[0]
    g = cv2.equalizeHist(g).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 1.2)
    mag = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    v = cv2.resize(mag, (LADO_HUELLA, LADO_HUELLA), interpolation=cv2.INTER_AREA).ravel()
    v = (v - v.mean()) / (v.std() + 1e-6)
    return v.astype(np.float32), aspecto


def similitud(h1, h2):
    """0–100: correlación de las formas, castigada si la proporción de la foto es muy distinta."""
    (v1, a1), (v2, a2) = h1, h2
    corr = float(np.dot(v1, v2) / len(v1))
    prop = min(a1, a2) / max(a1, a2)
    return max(0.0, corr) * 100 * (prop ** 0.5)


class Cache:
    def __init__(self, archivo=None):
        self.archivo = Path(archivo) if archivo else None
        self.datos = {}
        if self.archivo and self.archivo.exists():
            try:
                self.datos = json.loads(self.archivo.read_text())
            except (OSError, ValueError):
                self.datos = {}

    def huella(self, ruta):
        st = Path(ruta).stat()
        clave = f"{ruta}|{st.st_size}|{st.st_mtime_ns}"
        if clave not in self.datos:
            v, a = huella(ruta)
            self.datos[clave] = [v.round(4).tolist(), a]
        v, a = self.datos[clave]
        return np.asarray(v, np.float32), a

    def guardar(self):
        if self.archivo:
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            self.archivo.write_text(json.dumps(self.datos))


# ---------- emparejar ----------
def emparejar(carpeta_antes, carpeta_despues, umbral=85, manual=None, cache=None, avisar=lambda i, n: None,
              cancelado=lambda: False):
    """Devuelve (pares, solo_antes, solo_despues).
    pares: [{"nombre", "antes", "despues", "por": nombre|manual|parecido|contenido, "similitud"}]"""
    antes, despues = listar(carpeta_antes), listar(carpeta_despues)
    libres_d = {d.stem.lower(): d for d in despues}
    pares, sin = [], []
    manual = {k: Path(v) for k, v in (manual or {}).items() if Path(v).is_file()}
    usados = set()
    for a in antes:  # 1 y 2
        if a.name in manual:
            pares.append({"nombre": a.name, "antes": a, "despues": manual[a.name], "por": "manual"})
            usados.add(str(manual[a.name]))
        elif a.stem.lower() in libres_d and str(libres_d[a.stem.lower()]) not in usados:
            d = libres_d[a.stem.lower()]
            pares.append({"nombre": a.name, "antes": a, "despues": d, "por": "nombre"})
            usados.add(str(d))
        else:
            sin.append(a)
    resto_d = [d for d in despues if str(d) not in usados]
    # 3 · nombre parecido: al «después» se le quitan los agregados del editor y se compara con el
    #     nombre COMPLETO del «antes»; solo si la coincidencia es única
    por_nombre = {a.stem.lower(): a for a in sin}
    candidatos = {}
    for d in resto_d:
        for v in variantes_nombre(d)[1:]:
            if v in por_nombre:
                candidatos.setdefault(v, []).append(d)
                break
    quedan = []
    for a in sin:
        cand = candidatos.get(a.stem.lower(), [])
        if len(cand) == 1:
            pares.append({"nombre": a.name, "antes": a, "despues": cand[0], "por": "parecido"})
            usados.add(str(cand[0]))
        else:
            quedan.append(a)
    resto_d = [d for d in resto_d if str(d) not in usados]
    # 4 · por contenido
    if quedan and resto_d:
        cache = cache or Cache()
        total, hechos = len(quedan) + len(resto_d), 0
        ha, hd = [], []
        for lista, destino in ((quedan, ha), (resto_d, hd)):
            for f in lista:
                if cancelado():
                    cache.guardar()
                    return pares, quedan, resto_d
                try:
                    destino.append(cache.huella(f))
                except (OSError, ValueError):
                    destino.append(None)
                hechos += 1
                avisar(hechos, total)
        cache.guardar()
        candidatos = []
        for i, x in enumerate(ha):
            for j, y in enumerate(hd):
                if x is not None and y is not None:
                    s = similitud(x, y)
                    if s >= umbral:
                        candidatos.append((s, i, j))
        tomados_a, tomados_d = set(), set()
        for s, i, j in sorted(candidatos, reverse=True):
            if i in tomados_a or j in tomados_d:
                continue
            tomados_a.add(i)
            tomados_d.add(j)
            pares.append({"nombre": quedan[i].name, "antes": quedan[i], "despues": resto_d[j], "por": "contenido",
                          "similitud": round(s, 1)})
        quedan = [a for i, a in enumerate(quedan) if i not in tomados_a]
        resto_d = [d for j, d in enumerate(resto_d) if j not in tomados_d]
    pares.sort(key=lambda p: p["nombre"].lower())
    return pares, quedan, resto_d
