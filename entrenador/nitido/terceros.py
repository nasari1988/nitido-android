"""Pesos de terceros autorizados (regla 4: tu autorización, versión fija, huella sha256, solo safetensors,
lectura aislada, sin claves).

ResNet-34 de timm, entrenada con ImageNet-1k (receta «a1»). Licencia de los pesos: Apache-2.0.
https://huggingface.co/timm/resnet34.a1_in1k — commit fijo 19cbb59c79ac0ee9142c596cdf336d3beb9683d2.
Solo se usa como punto de partida del codificador; lo que viaja al teléfono es tu modelo ya afinado.
"""
import hashlib
import json
import multiprocessing as mp
import os
import shutil
import subprocess

import numpy as np

from . import rutas

NOMBRE = "resnet34.a1_in1k"
COMMIT = "19cbb59c79ac0ee9142c596cdf336d3beb9683d2"
URL = f"https://huggingface.co/timm/{NOMBRE}/resolve/{COMMIT}/model.safetensors"
SHA256 = "829a220f9529d2b1ffdc8719d3273463001e0daf411eaf1916865d9db62c0ed2"
TAMANO_MB = 87.3
ARCHIVO = rutas.CONFIG_DIR / "modelos" / NOMBRE / COMMIT[:7] / "model.safetensors"

_TIPOS = {"F32": np.float32, "F16": np.float16, "F64": np.float64, "I64": np.int64, "I32": np.int32}


def _sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def asegurar(avisar=print):
    """Baja el archivo la primera vez (sin claves: la descarga es pública) y exige la huella fijada."""
    if ARCHIVO.exists() and _sha256(ARCHIVO) == SHA256:
        return ARCHIVO
    ARCHIVO.unlink(missing_ok=True)
    if not shutil.which("curl"):
        raise RuntimeError("no encuentro curl para bajar el modelo existente")
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    parcial = ARCHIVO.with_suffix(".parcial")
    avisar(f"bajando el modelo existente {NOMBRE} ({TAMANO_MB} MB, commit {COMMIT[:7]})…")
    entorno = {k: v for k, v in os.environ.items() if not k.upper().startswith(("HF_", "HUGGING", "GITHUB", "GH_"))}
    r = subprocess.run(["curl", "-fL", "--retry", "3", "-sS", "-o", str(parcial), URL],
                       capture_output=True, text=True, timeout=1800, env=entorno)
    if r.returncode != 0:
        parcial.unlink(missing_ok=True)
        raise RuntimeError(f"no se pudo bajar el modelo existente: {r.stderr.strip()[-200:]}")
    h = _sha256(parcial)
    if h != SHA256:
        parcial.unlink(missing_ok=True)
        raise RuntimeError(f"la huella del modelo existente no coincide ({h[:12]}…): no lo uso")
    parcial.replace(ARCHIVO)
    avisar(f"modelo existente listo · huella sha256 verificada: {SHA256}")
    return ARCHIVO


def leer_safetensors(ruta):
    """Lee un .safetensors como datos puros (cabecera JSON + números). No ejecuta nada del archivo."""
    with open(ruta, "rb") as f:
        n = int.from_bytes(f.read(8), "little")
        if not 0 < n < 50_000_000:
            raise ValueError("cabecera de safetensors inválida")
        cabeza = json.loads(f.read(n))
        datos = f.read()
    salida = {}
    for nombre, info in cabeza.items():
        if nombre == "__metadata__":
            continue
        tipo = _TIPOS.get(info["dtype"])
        if tipo is None:
            raise ValueError(f"tipo no soportado en {nombre}: {info['dtype']}")
        a, b = info["data_offsets"]
        arr = np.frombuffer(datos[a:b], dtype=tipo).reshape(info["shape"])
        salida[nombre] = arr.astype(np.float32) if arr.dtype.kind == "f" else arr.copy()
    return salida


def _leer_aparte(ruta, conn):
    for k in list(os.environ):
        if any(p in k.upper() for p in ("TOKEN", "KEY", "SECRET", "PASS")):
            os.environ.pop(k, None)
    try:
        conn.send(("ok", leer_safetensors(ruta)))
    except Exception as e:  # noqa: BLE001
        conn.send(("error", str(e)))


def pesos(avisar=print):
    """Los pesos como {nombre: numpy}, leídos en un proceso aparte (lectura aislada)."""
    ruta = asegurar(avisar)
    ctx = mp.get_context("spawn")
    a, b = ctx.Pipe()
    p = ctx.Process(target=_leer_aparte, args=(ruta, b), daemon=True)
    p.start()
    if not a.poll(300):
        p.kill()
        raise RuntimeError("la lectura del modelo existente no terminó")
    estado, valor = a.recv()
    p.join(10)
    if estado != "ok":
        raise RuntimeError(f"no se pudo leer el modelo existente: {valor}")
    return valor
