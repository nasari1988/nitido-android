"""SDK de Qualcomm (QAIRT): se descarga solo, se verifica y se le prepara su Python 3.10 aparte.
Debe ser EXACTAMENTE 2.42.0.251225: la QNN que trae Nítido (ONNX Runtime 1.29) rechaza contextos
compilados con versiones más nuevas (QNN_DEVICE_ERROR_INVALID_CONFIG)."""
import hashlib
import os
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from .. import rutas

VERSION = "2.42.0.251225"
URL = (f"https://softwarecenter.qualcomm.com/api/download/software/sdks/Qualcomm_AI_Runtime_Community/All/"
       f"{VERSION}/v{VERSION}.zip")
SHA256_ESPERADO = None  # se fija en el código cuando confirmes la huella de tu primera descarga
SOC_ID = "43"           # perfil «8 Gen 2», el que Nítido usa en el SM8735
DSP_ARCH = "v73"
UV = "uv==0.13.13"
PAQUETES_SDK = ["numpy==1.26.4", "onnx==1.16.1", "protobuf==3.20.3", "pyyaml==6.0.2", "packaging==24.2",
                "pandas==2.2.3"]

CARPETA = rutas.RAIZ / "sdk"
VENV_SDK = rutas.RAIZ / ".venv-sdk"
PY_SDK = VENV_SDK / "bin" / "python"


class FaltaAlgo(RuntimeError):
    """Algo que el programa no puede resolver solo (lo explica el mensaje)."""


def raiz():
    d = CARPETA / "qairt" / VERSION
    return d if (d / "bin" / "x86_64-linux-clang").is_dir() else None


def _ldconfig():
    try:
        return subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def python310():
    """(python3.10, carpeta de libpython3.10.so o None si está en el sistema) o (None, None)."""
    propio = CARPETA / "python"
    for exe in sorted(propio.glob("cpython-3.10*/bin/python3.10")):
        lib = exe.parent.parent / "lib"
        if (lib / "libpython3.10.so.1.0").exists():
            return exe, lib
    exe = shutil.which("python3.10")
    if exe and "libpython3.10.so.1.0" in _ldconfig():
        return Path(exe), None
    return None, None


def libcxx_ok():
    l = _ldconfig()
    return "libc++.so.1 " in l and "libc++abi.so.1 " in l


def sha_guardada():
    f = CARPETA / "sha256.txt"
    return f.read_text().strip() if f.exists() else None


def estado():
    py, _ = python310()
    e = {"sdk": raiz() is not None, "python310": py is not None, "venv_sdk": PY_SDK.exists(),
         "libcxx": libcxx_ok(), "sha256": sha_guardada()}
    e["listo"] = all(e[k] for k in ("sdk", "python310", "venv_sdk", "libcxx"))
    return e


def entorno():
    """Variables para correr las herramientas del SDK."""
    r = raiz()
    _, libpy = python310()
    env = dict(os.environ)
    libs = [str(r / "lib" / "x86_64-linux-clang")] + ([str(libpy)] if libpy else []) + ["/usr/lib/llvm-18/lib"]
    env["LD_LIBRARY_PATH"] = ":".join(libs + [env.get("LD_LIBRARY_PATH", "")]).rstrip(":")
    env["PYTHONPATH"] = str(r / "lib" / "python")
    env["QNN_SDK_ROOT"] = str(r)
    env["PATH"] = str(r / "bin" / "x86_64-linux-clang") + ":" + env.get("PATH", "")
    return env


def _correr(cmd, avisar, **kw):
    avisar("$ " + " ".join(str(c) for c in cmd))
    p = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    salida = []
    for linea in p.stdout:
        linea = linea.rstrip()
        salida.append(linea)
        if linea:
            avisar(linea)
    if p.wait() != 0:
        raise RuntimeError(f"falló: {Path(str(cmd[0])).name} (código {p.returncode})")
    return "\n".join(salida)


def descargar(avisar, progreso=lambda hecho, total: None, cancelado=lambda: False):
    CARPETA.mkdir(parents=True, exist_ok=True)
    zipf, parcial = CARPETA / f"v{VERSION}.zip", CARPETA / f"v{VERSION}.zip.part"
    if not zipf.exists():
        avisar(f"descargando QAIRT {VERSION} de Qualcomm (pesa más de 1 GB)…")
        h = hashlib.sha256()
        with urllib.request.urlopen(URL, timeout=60) as r, open(parcial, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            hecho = 0
            while True:
                if cancelado():
                    raise RuntimeError("descarga cancelada")
                bloque = r.read(1 << 20)
                if not bloque:
                    break
                f.write(bloque)
                h.update(bloque)
                hecho += len(bloque)
                progreso(hecho, total)
        parcial.replace(zipf)
        (CARPETA / "sha256.txt").write_text(h.hexdigest())
    huella = sha_guardada() or hashlib.sha256(zipf.read_bytes()).hexdigest()
    avisar(f"huella sha256 del SDK: {huella}")
    if SHA256_ESPERADO and huella != SHA256_ESPERADO:
        zipf.unlink()
        raise RuntimeError("la huella del SDK no coincide con la esperada; se borró la descarga")
    return zipf


def extraer(zipf, avisar):
    if raiz():
        return
    avisar("descomprimiendo el SDK…")
    if shutil.which("unzip"):  # unzip conserva los permisos de ejecución
        _correr(["unzip", "-q", "-o", zipf, "-d", CARPETA], avisar)
    else:
        with zipfile.ZipFile(zipf) as z:
            for info in z.infolist():
                destino = z.extract(info, CARPETA)
                modo = info.external_attr >> 16
                if modo:
                    os.chmod(destino, modo)
        for f in (CARPETA / "qairt").glob("*/bin/**/*"):
            if f.is_file():
                f.chmod(f.stat().st_mode | stat.S_IXUSR)
    if not raiz():
        raise RuntimeError(f"el zip no trae qairt/{VERSION}")


def preparar_python(avisar):
    py, _ = python310()
    if py is None:
        avisar("instalando Python 3.10 propio para el SDK (con uv, sin tocar tu sistema)…")
        _correr([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", UV], avisar)
        _correr([sys.executable, "-m", "uv", "python", "install", "3.10", "--install-dir", CARPETA / "python"], avisar)
        py, _ = python310()
        if py is None:
            raise FaltaAlgo("No conseguí un Python 3.10 con libpython3.10.so. Instálalo con:\n"
                            "  sudo apt install python3.10 libpython3.10 python3.10-venv\n"
                            "(en Pop!_OS 24.04 primero: sudo add-apt-repository ppa:deadsnakes/ppa)")
    if not PY_SDK.exists():
        avisar(f"creando el entorno del SDK en {VENV_SDK}…")
        _correr([py, "-m", "venv", VENV_SDK], avisar)
    _correr([PY_SDK, "-m", "pip", "install", "-q", "--disable-pip-version-check", *PAQUETES_SDK], avisar)


def instalar(avisar, progreso=lambda h, t: None, cancelado=lambda: False):
    """Deja el SDK listo. Lanza FaltaAlgo con instrucciones si necesita algo con sudo."""
    if not libcxx_ok():
        raise FaltaAlgo("Las herramientas del SDK necesitan las librerías C++ de LLVM. Instálalas una vez con:\n"
                        "  sudo apt install libc++1 libc++abi1 libunwind8")
    extraer(descargar(avisar, progreso, cancelado), avisar)
    preparar_python(avisar)
    avisar("probando qairt-converter…")
    _correr([PY_SDK, raiz() / "bin" / "x86_64-linux-clang" / "qairt-converter", "--help"],
            lambda t: None, env=entorno())
    avisar(f"SDK QAIRT {VERSION} listo")
