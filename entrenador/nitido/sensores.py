"""Lecturas del equipo: CPU y RAM con psutil, GPU y VRAM con NVML (nvidia-ml-py).
Nunca revienta: lo que no se puede leer vuelve como None y la ventana muestra «sin sensor»."""
import psutil

NOMBRES_RAM = ("jc42", "spd5118", "dimm", "ram", "memory")


def _temp_cpu(temps):
    for clave in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
        lecturas = temps.get(clave) or []
        for t in lecturas:
            if t.label in ("Package id 0", "Tctl", "Tdie"):
                return t.current
        if lecturas:
            return max(t.current for t in lecturas)
    return None


def _temp_ram(temps):
    valores = [t.current for k, ls in temps.items() if any(n in k.lower() for n in NOMBRES_RAM) for t in ls]
    return max(valores) if valores else None


class Sensores:
    def __init__(self):
        self.nvml = None
        self.h = None
        self.error_nvml = None
        try:
            import pynvml
            pynvml.nvmlInit()
            self.h = pynvml.nvmlDeviceGetHandleByIndex(0)
            self.nvml = pynvml
            self.nombre_gpu = pynvml.nvmlDeviceGetName(self.h)
            if isinstance(self.nombre_gpu, bytes):
                self.nombre_gpu = self.nombre_gpu.decode()
        except Exception as e:  # noqa: BLE001  (sin driver, modo integrado, etc.)
            self.error_nvml = str(e)
            self.nombre_gpu = None
        psutil.cpu_percent(None)  # la primera lectura de psutil siempre es 0

    def leer(self):
        d = {"cpu_pct": psutil.cpu_percent(None), "cpu_c": None, "ram_c": None,
             "gpu_pct": None, "gpu_c": None, "vram_usada_gb": None, "vram_total_gb": None}
        vm = psutil.virtual_memory()
        d["ram_usada_gb"] = (vm.total - vm.available) / 1e9
        d["ram_total_gb"] = vm.total / 1e9
        d["ram_pct"] = vm.percent
        try:
            temps = psutil.sensors_temperatures()
            d["cpu_c"] = _temp_cpu(temps)
            d["ram_c"] = _temp_ram(temps)
        except (AttributeError, OSError):
            pass
        if self.nvml:
            n, h = self.nvml, self.h
            for clave, f in (("gpu_pct", lambda: n.nvmlDeviceGetUtilizationRates(h).gpu),
                             ("gpu_c", lambda: n.nvmlDeviceGetTemperature(h, n.NVML_TEMPERATURE_GPU))):
                try:
                    d[clave] = f()
                except Exception:  # noqa: BLE001
                    pass
            try:
                m = n.nvmlDeviceGetMemoryInfo(h)
                d["vram_usada_gb"], d["vram_total_gb"] = m.used / 1e9, m.total / 1e9
            except Exception:  # noqa: BLE001
                pass
        return d

    def cerrar(self):
        if self.nvml:
            try:
                self.nvml.nvmlShutdown()
            except Exception:  # noqa: BLE001
                pass
