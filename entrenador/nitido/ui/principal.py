"""Ventana principal. En la Fase 0 solo confirma que el entorno quedó listo;
los 5 pasos, el menú y el monitor llegan en las Fases 1 y 2."""
import json

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout

from .. import VERSION, instalar, rutas
from .estilo import Fondo, etiqueta, tarjeta


class Principal(Fondo):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nítido Entrenador")
        self.resize(1280, 800)
        marca = instalar.leer_marca() or {}
        cfg = rutas.leer_config()
        gpu = marca.get("gpu") or {}

        t = tarjeta()
        caja = QVBoxLayout(t)
        caja.setContentsMargins(36, 32, 36, 32)
        caja.setSpacing(12)
        caja.addWidget(etiqueta(f"Versión {VERSION}", "lbl"))
        caja.addWidget(etiqueta("El Entrenador está listo", "h1"))
        if gpu.get("disponible") and not cfg.get("usar_cpu"):
            equipo = f"Entrenará con la tarjeta: {gpu.get('nombre')} · {gpu.get('vram_gb')} GB · CUDA {gpu.get('cuda')}"
        else:
            equipo = "Entrenará solo con el procesador (más lento)."
        caja.addWidget(etiqueta(equipo, "fuerte", ajustar=True))
        caja.addWidget(etiqueta(f"PyTorch {marca.get('torch')} ({marca.get('indice')}) · Python {marca.get('python')}"
                                f" · {marca.get('sistema')} · preparado el {marca.get('fecha')}", "lbl", ajustar=True))
        caja.addWidget(etiqueta("La ventana con los 5 pasos, los menús y el monitor del equipo llega en las "
                                "siguientes fases.", None, ajustar=True))
        caja.addStretch(1)
        fila = QHBoxLayout()
        detalle = QPushButton("Copiar detalles del equipo")
        detalle.clicked.connect(lambda: self._copiar(marca))
        fila.addWidget(detalle)
        fila.addStretch(1)
        caja.addLayout(fila)

        fuera = QVBoxLayout(self)
        fuera.setContentsMargins(48, 48, 48, 48)
        fuera.addWidget(t)

    def _copiar(self, marca):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(json.dumps(marca, indent=2, ensure_ascii=False))
