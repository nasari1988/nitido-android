"""Encontrar a la persona (o personas) en una foto con el modelo de MediaPipe que autorizaste:
selfie_multiclass_256x256, versión fija float32/1 (licencia Apache-2.0, de Google).

- Entra la foto RGB en [0, 1] a 256×256; salen 6 probabilidades por píxel: fondo, cabello, piel del cuerpo,
  piel de la cara, ropa y accesorios. Persona = 1 − fondo (si hay varias, salen todas juntas).
- Se descarga una sola vez del sitio de Google y solo se acepta si su huella sha256 es la fijada aquí
  (la misma de las copias públicas de 16 371 837 bytes); si no coincide, no se usa.
- Lectura aislada: el modelo se abre en un proceso aparte, sin red y sin tus claves; solo recibe la foto
  reducida y devuelve la máscara. Tus fotos no salen de tu PC.
- Si no se puede usar (sin internet la primera vez, sin el paquete), la app sigue con el método de fondo liso.
"""
import hashlib
import importlib.util
import multiprocessing as mp
import os
import shutil
import subprocess


import numpy as np

from . import rutas

NOMBRE = "selfie_multiclass_256x256"
VERSION = "float32/1"
_BASE = f"https://storage.googleapis.com/mediapipe-models/image_segmenter/{NOMBRE}"
# la ruta con versión fija, y la de «latest» solo como respaldo: en los dos casos manda la huella
URLS = (f"{_BASE}/{VERSION}/{NOMBRE}.tflite", f"{_BASE}/float32/latest/{NOMBRE}.tflite")
SHA256 = "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0"
TAMANO = 16_371_837
CARPETA = rutas.CONFIG_DIR / "modelos" / NOMBRE / VERSION.replace("/", "-")
ARCHIVO = CARPETA / f"{NOMBRE}.tflite"
LADO = 256


def _sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def huella_fijada():
    return SHA256


def preparar(avisar=print):
    """Deja el modelo listo (bajándolo la primera vez) y comprueba su huella. Devuelve la ruta o lanza error."""
    if importlib.util.find_spec("ai_edge_litert") is None:
        raise RuntimeError("falta el paquete ai-edge-litert (vuelve a correr instalar.sh)")
    if ARCHIVO.exists() and _sha256(ARCHIVO) == SHA256:
        return ARCHIVO
    ARCHIVO.unlink(missing_ok=True)
    if not shutil.which("curl"):
        raise RuntimeError("no encuentro curl para bajar el detector de personas")
    CARPETA.mkdir(parents=True, exist_ok=True)
    parcial = ARCHIVO.with_suffix(".parcial")
    avisar(f"bajando el detector de personas de MediaPipe ({NOMBRE}, {VERSION}, 16 MB)…")
    errores = []
    for url in URLS:
        r = subprocess.run(["curl", "-fL", "--retry", "3", "-sS", "-o", str(parcial), url],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            errores.append(r.stderr.strip()[-120:])
            continue
        h = _sha256(parcial)
        if h == SHA256:
            parcial.replace(ARCHIVO)
            avisar(f"detector de personas listo · huella sha256 verificada: {SHA256}")
            return ARCHIVO
        errores.append(f"huella distinta ({h[:12]}…), no lo uso")
    parcial.unlink(missing_ok=True)
    raise RuntimeError("no se pudo bajar el detector de personas: " + " · ".join(errores))


def _trabajador(ruta, conn):
    """Proceso aparte: abre el modelo y responde máscaras. Sin red (no hay nada que la use) ni claves."""
    for k in list(os.environ):
        if any(p in k.upper() for p in ("TOKEN", "KEY", "SECRET", "PASS", "GITHUB", "PROXY")):
            os.environ.pop(k, None)
    from ai_edge_litert.interpreter import Interpreter
    it = Interpreter(model_path=str(ruta), num_threads=2)
    it.allocate_tensors()
    ent, sal = it.get_input_details()[0], it.get_output_details()[0]
    conn.send(("listo", [int(x) for x in ent["shape"]], [int(x) for x in sal["shape"]]))
    while True:
        img = conn.recv()
        if img is None:
            break
        it.set_tensor(ent["index"], img[None].astype(np.float32))
        it.invoke()
        conn.send(it.get_tensor(sal["index"])[0])


class Detector:
    """with Detector() as det: mascara = det.persona(rgb)  → float32 H×W en [0, 1]."""

    def __init__(self, avisar=print):
        self.ruta = preparar(avisar)
        self.proc = None

    def __enter__(self):
        ctx = mp.get_context("spawn")
        self.conn, otro = ctx.Pipe()
        self.proc = ctx.Process(target=_trabajador, args=(self.ruta, otro), daemon=True)
        self.proc.start()
        if not self.conn.poll(60):
            self.cerrar()
            raise RuntimeError("el detector de personas no arrancó")
        estado, e_forma, s_forma = self.conn.recv()
        if e_forma != [1, LADO, LADO, 3] or s_forma[-1] != 6:
            self.cerrar()
            raise RuntimeError(f"el detector de personas no tiene la forma esperada ({e_forma} → {s_forma})")
        return self

    def persona(self, rgb):
        import cv2
        h, w = rgb.shape[:2]
        lado = max(h, w)
        arr, izq = (lado - h) // 2, (lado - w) // 2
        cuadro = cv2.copyMakeBorder(rgb, arr, lado - h - arr, izq, lado - w - izq, cv2.BORDER_REPLICATE)
        x = cv2.resize(cuadro, (LADO, LADO), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        self.conn.send(x)
        if not self.conn.poll(120):
            raise RuntimeError("el detector de personas no respondió")
        prob = self.conn.recv()
        p = 1.0 - prob[..., 0]  # todo lo que no es fondo
        p = cv2.resize(p.astype(np.float32), (lado, lado), interpolation=cv2.INTER_LINEAR)
        return np.clip(p[arr:arr + h, izq:izq + w], 0, 1)

    def cerrar(self):
        if self.proc is not None:
            try:
                self.conn.send(None)
            except (OSError, BrokenPipeError):
                pass
            self.proc.join(5)
            if self.proc.is_alive():
                self.proc.kill()
            self.proc = None

    def __exit__(self, *_):
        self.cerrar()


def abrir(avisar=print):
    """El detector listo para usar, o None (y avisa por qué) si no se puede: se sigue con el fondo liso."""
    if os.environ.get("NITIDO_SIN_PERSONA"):
        avisar("detector de personas desactivado (autoprueba con fotos inventadas)")
        return None
    try:
        return Detector(avisar).__enter__()
    except Exception as e:  # noqa: BLE001 — cualquier falla: seguir sin detector, avisando
        avisar(f"sin detector de personas ({e}); se usa el método de fondo liso")
        return None


def caja(mascara, margen):
    """Caja (x0, y0, x1, y1) de la persona en la máscara, con margen (fracción del lado mayor), o None."""
    h, w = mascara.shape[:2]
    filas = np.where((mascara > 0.5).sum(1) >= max(2, w // 200))[0]
    cols = np.where((mascara > 0.5).sum(0) >= max(2, h // 200))[0]
    if len(filas) < h * 0.05 or len(cols) < w * 0.02:
        return None
    mg = margen * max(h, w)
    x0, y0 = max(0, int(cols[0] - mg)), max(0, int(filas[0] - mg))
    x1, y1 = min(w, int(cols[-1] + 1 + mg)), min(h, int(filas[-1] + 1 + mg))
    if (x1 - x0) * (y1 - y0) > 0.95 * w * h:
        return None
    return x0, y0, x1, y1
