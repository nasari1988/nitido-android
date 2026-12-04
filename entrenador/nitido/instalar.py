"""Qué se instala en el venv y cómo saber si ya quedó listo."""
import hashlib
import json
import time

from . import rutas

TORCH = "2.7.1"
TORCHVISION = "0.22.1"
# índices de PyTorch con su CUDA mínima del driver; la GTX 1650 (Turing, sm_75) entra en todos
INDICES = [("cu128", (12, 8)), ("cu126", (12, 6)), ("cu118", (11, 8))]


def elegir_indice(cuda_max):
    """'12.4' (lo que reporta nvidia-smi) -> el índice más nuevo que acepta ese driver, o 'cpu'."""
    if not cuda_max:
        return "cpu"
    try:
        v = tuple(int(x) for x in cuda_max.split(".")[:2])
    except ValueError:
        return "cpu"
    for etiqueta, minimo in INDICES:
        if v >= minimo:
            return etiqueta
    return "cpu"


def url_indice(etiqueta):
    return f"https://download.pytorch.org/whl/{etiqueta}"


def huella():
    """Cambia si cambian requisitos.txt o las versiones de PyTorch: entonces se vuelve a preparar."""
    h = hashlib.sha256(rutas.REQUISITOS.read_bytes())
    h.update(f"{TORCH}|{TORCHVISION}".encode())
    return h.hexdigest()[:16]


def pasos(etiqueta):
    """(fila de la ventana, texto, comando) en orden."""
    py = str(rutas.VENV_PY)
    pip = [py, "-m", "pip", "install", "--disable-pip-version-check"]
    return [
        ("torch", "Preparando pip…", pip + [rutas.pin_de("pip")]),
        ("torch", f"Descargando PyTorch {TORCH} ({etiqueta})…",
         pip + ["--progress-bar", "raw", f"torch=={TORCH}", f"torchvision=={TORCHVISION}",
                "--index-url", url_indice(etiqueta)]),
        ("deps", "Instalando lo demás…", pip + ["--progress-bar", "raw", "-r", str(rutas.REQUISITOS)]),
    ]


# Se corre dentro del venv en un proceso aparte; la última línea es JSON
PRUEBA_GPU = r"""
import json
d = {}
try:
    import torch
    d = {"torch": torch.__version__, "cuda": torch.version.cuda, "disponible": torch.cuda.is_available()}
    if d["disponible"]:
        d["nombre"] = torch.cuda.get_device_name(0)
        d["capacidad"] = "sm_%d%d" % torch.cuda.get_device_capability(0)
        d["vram_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 2)
        x = torch.randn(512, 512, device="cuda", dtype=torch.float16)
        d["prueba"] = bool(torch.isfinite((x @ x).sum()).item())
except Exception as e:
    d["error"] = repr(e)
print(json.dumps(d))
"""


def leer_marca():
    try:
        return json.loads(rutas.MARCA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def marca_vigente():
    m = leer_marca()
    return bool(m) and m.get("huella") == huella()


def escribir_marca(datos):
    datos = dict(datos, huella=huella(), fecha=time.strftime("%Y-%m-%d %H:%M"))
    rutas.MARCA.write_text(json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8")
