"""Registro de la app: cada línea sale en la terminal, en la ventana «Registro» y en registros/."""
import time

from PySide6.QtCore import QObject, Signal

from . import rutas


class _Registro(QObject):
    linea = Signal(str)

    def __init__(self):
        super().__init__()
        self.lineas = []
        self.archivo = None

    def __call__(self, texto):
        if self.archivo is None:
            rutas.REGISTROS.mkdir(parents=True, exist_ok=True)
            self.archivo = rutas.REGISTROS / time.strftime("app-%Y%m%d-%H%M%S.log")
        l = time.strftime("[%H:%M:%S] ") + texto
        self.lineas.append(l)
        print(l, flush=True)
        try:
            with open(self.archivo, "a", encoding="utf-8") as f:
                f.write(l + "\n")
        except OSError:
            pass
        self.linea.emit(l)


log = _Registro()
