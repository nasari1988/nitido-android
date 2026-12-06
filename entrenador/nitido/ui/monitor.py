"""Panel del monitor, siempre visible a la derecha: CPU, RAM, GPU y VRAM cada segundo.
Si una temperatura pasa de su límite se pinta en naranja; no hay aviso ni pausa automática
(la laptop se frena sola si de verdad se calienta)."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QProgressBar, QVBoxLayout

from .. import instalar, rutas
from ..registro import log
from ..sensores import Sensores
from .estilo import NARANJA, VERDE, etiqueta, tarjeta


def _c(v):
    return "sin sensor" if v is None else f"{v:.0f} °C"


class Medidor(QFrame):
    def __init__(self, nombre, sub):
        super().__init__()
        self.setObjectName("tarjeta")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        arriba = QHBoxLayout()
        arriba.addWidget(etiqueta(nombre, "fuerte"))
        arriba.addStretch(1)
        self.valor = etiqueta("—", "valor")
        arriba.addWidget(self.valor)
        v.addLayout(arriba)
        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        self.barra.setRange(0, 100)
        v.addWidget(self.barra)
        abajo = QHBoxLayout()
        self.sub = etiqueta(sub, "lbl")
        self.temp = etiqueta("", "lbl")
        abajo.addWidget(self.sub)
        abajo.addStretch(1)
        abajo.addWidget(self.temp)
        v.addLayout(abajo)

    def poner(self, valor, pct, sub, temp="", caliente=False):
        self.valor.setText(valor)
        self.barra.setValue(int(round(pct or 0)))
        self.sub.setText(sub)
        self.temp.setText(temp)
        color = NARANJA if caliente else VERDE
        self.barra.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 4px; }}")
        self.temp.setStyleSheet(f"color:{NARANJA};font-weight:600;" if caliente else "")
        self.setStyleSheet(f"QFrame#tarjeta {{ border: 1px solid {NARANJA}; }}" if caliente else "")


class Monitor(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("monitor")
        self.setFixedWidth(340)
        self.ultima = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 20, 16, 16)
        v.setSpacing(12)
        arriba = QHBoxLayout()
        arriba.addWidget(etiqueta("Monitor del equipo", "fuerte"))
        arriba.addStretch(1)
        arriba.addWidget(etiqueta("cada 1 s", "lbl"))
        v.addLayout(arriba)
        self.m = {k: Medidor(n, "") for k, n in (("cpu", "CPU"), ("ram", "RAM"), ("gpu", "GPU"), ("vram", "VRAM"))}
        for w in self.m.values():
            v.addWidget(w)
        v.addStretch(1)

        marca = instalar.leer_marca() or {}
        gpu = marca.get("gpu") or {}
        card = tarjeta(sombra=False)
        c = QVBoxLayout(card)
        c.setContentsMargins(16, 12, 16, 12)
        c.setSpacing(4)
        if gpu.get("disponible") and not rutas.leer_config().get("usar_cpu"):
            c.addWidget(etiqueta(f"{gpu.get('nombre')} · {gpu.get('vram_gb')} GB", "fuerte", ajustar=True))
            c.addWidget(etiqueta(f"✓ PyTorch ve la tarjeta (CUDA {gpu.get('cuda')})", "lbl"))
        else:
            c.addWidget(etiqueta("Entrenando solo con el procesador", "fuerte", ajustar=True))
            c.addWidget(etiqueta("Para usar la tarjeta: Ayuda › Activar la NVIDIA", "lbl", ajustar=True))
        c.addWidget(etiqueta(f"PyTorch {marca.get('torch', '?')} · {marca.get('indice', '?')}", "lbl"))
        v.addWidget(card)

        self.sensores = Sensores()
        if self.sensores.error_nvml:
            log(f"monitor: NVML no disponible ({self.sensores.error_nvml}); GPU y VRAM sin sensor")
        self.reloj = QTimer(self)
        self.reloj.timeout.connect(self.actualizar)
        self.reloj.start(1000)
        self.actualizar()

    def actualizar(self):
        d = self.ultima = self.sensores.leer()
        cfg = rutas.leer_config()
        lim_cpu, lim_gpu = cfg.get("limite_cpu_c", 90), cfg.get("limite_gpu_c", 83)
        cpu_cal = d["cpu_c"] is not None and d["cpu_c"] >= lim_cpu
        gpu_cal = d["gpu_c"] is not None and d["gpu_c"] >= lim_gpu
        self.m["cpu"].poner(f"{d['cpu_pct']:.0f} %", d["cpu_pct"], f"{psutil_cpus()}", _c(d["cpu_c"]), cpu_cal)
        self.m["ram"].poner(f"{d['ram_usada_gb']:.1f} GB", d["ram_pct"],
                            f"de {d['ram_total_gb']:.1f} GB · {d['ram_pct']:.0f} %", _c(d["ram_c"]))
        if d["gpu_pct"] is None and d["gpu_c"] is None:
            self.m["gpu"].poner("—", 0, "sin sensor (NVML)", "")
        else:
            self.m["gpu"].poner(f"{d['gpu_pct'] or 0} %", d["gpu_pct"], self.sensores.nombre_gpu or "GPU",
                                _c(d["gpu_c"]), gpu_cal)
        if d["vram_total_gb"]:
            self.m["vram"].poner(f"{d['vram_usada_gb']:.1f} GB", 100 * d["vram_usada_gb"] / d["vram_total_gb"],
                                 f"de {d['vram_total_gb']:.1f} GB")
        else:
            self.m["vram"].poner("—", 0, "sin sensor (NVML)")

    def closeEvent(self, e):
        self.reloj.stop()
        self.sensores.cerrar()
        super().closeEvent(e)


def psutil_cpus():
    import psutil
    return f"{psutil.cpu_count(logical=False) or '?'} núcleos / {psutil.cpu_count() or '?'} hilos"
