"""Lo que el Entrenador revisa de la laptop. Solo biblioteca estándar y nunca falla:
si algo no se puede leer, lo dice en vez de romperse."""
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

MODOS = {"integrated": "Integrado (la NVIDIA está apagada)", "hybrid": "Híbrido",
         "nvidia": "NVIDIA", "compute": "Cómputo (NVIDIA solo para cálculo)"}


def correr(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def python_info():
    return {"version": platform.python_version(), "ejecutable": sys.executable}


def os_release():
    datos = {}
    try:
        for linea in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" in linea:
                k, v = linea.split("=", 1)
                datos[k] = v.strip().strip('"')
    except OSError:
        pass
    return {"nombre": datos.get("PRETTY_NAME", platform.platform()), "version": datos.get("VERSION_ID", "")}


def nvidia_en_pci():
    """¿Hay una tarjeta NVIDIA conectada, aunque el driver no la vea? (vendor 0x10de)"""
    for f in Path("/sys/bus/pci/devices").glob("*/vendor"):
        try:
            if f.read_text().strip() == "0x10de":
                return True
        except OSError:
            pass
    return False


def nvidia():
    if not shutil.which("nvidia-smi"):
        return {"hay_smi": False, "ok": False}
    code, out = correr(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                        "--format=csv,noheader,nounits"])
    if code != 0 or not out:
        return {"hay_smi": True, "ok": False, "error": out}
    partes = [p.strip() for p in out.splitlines()[0].split(",")]
    _, todo = correr(["nvidia-smi"])
    m = re.search(r"CUDA Version:\s*([\d.]+)", todo)
    return {"hay_smi": True, "ok": True, "nombre": partes[0], "driver": partes[1],
            "vram_mb": int(float(partes[2])) if len(partes) > 2 else None,
            "cuda_max": m.group(1) if m else None}


def modo_graficos():
    """Modo de gráficos de Pop!_OS (system76-power), o None si no se puede saber."""
    if not shutil.which("system76-power"):
        return None
    code, out = correr(["system76-power", "graphics"], timeout=10)
    return out.strip().lower() if code == 0 and out else None


def disco_libre_gb(ruta):
    try:
        return shutil.disk_usage(ruta).free / 1e9
    except OSError:
        return None


def sesion():
    return os.environ.get("XDG_SESSION_TYPE", "").lower()


def falta_xcb_cursor():
    """Qt 6.5+ necesita libxcb-cursor0 en X11; Ubuntu no siempre la trae."""
    if sesion() == "wayland" or not shutil.which("ldconfig"):
        return False
    code, out = correr(["ldconfig", "-p"])
    return code == 0 and "libxcb-cursor.so.0" not in out


def consejos_gpu(nv, modo, torch_ve=None):
    """Qué hacer, en palabras, cuando PyTorch no puede usar la NVIDIA."""
    c = []
    if modo == "integrated":
        c.append("Tu laptop está en modo de gráficos «Integrado», que apaga la NVIDIA. En el menú del "
                 "sistema (arriba a la derecha) elige «Híbrido» o «NVIDIA» y reinicia.")
    if modo == "integrated":
        pass
    elif not nv.get("hay_smi"):
        c.append("No encontré el driver de NVIDIA. En Pop!_OS se instala con:  "
                 "sudo apt install system76-driver-nvidia   y luego reinicia.")
    elif not nv.get("ok"):
        c.append("El driver de NVIDIA está instalado pero no responde. Revisa el modo de gráficos y "
                 "reinicia; si sigue igual, puede ser Secure Boot bloqueando el driver.")
    elif torch_ve is False:
        c.append("El driver responde pero PyTorch no ve la tarjeta. Cierra sesión, vuelve a entrar y "
                 "pulsa «Revisar de nuevo». Si sigue igual, mándame el registro.")
    if not c and not nvidia_en_pci():
        c.append("No veo ninguna tarjeta NVIDIA conectada.")
    c.append("Mientras tanto puedes seguir solo con el procesador: funciona igual, pero más lento.")
    return c


def resumen():
    nv = nvidia()
    modo = modo_graficos()
    return {"python": python_info(), "sistema": os_release(), "nvidia": nv, "nvidia_pci": nvidia_en_pci(),
            "modo_graficos": modo, "sesion": sesion()}
