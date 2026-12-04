"""Arranque de la aplicación Qt, ya dentro del venv."""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import acceso, instalar, rutas
from .ui import estilo


def main(argv):
    app = QApplication(argv)
    app.setApplicationName("Nítido Entrenador")
    app.setDesktopFileName(acceso.NOMBRE)
    app.setWindowIcon(QIcon(str(rutas.RECURSOS / "icono.svg")))
    estilo.aplicar(app)
    ventanas = []

    def abrir_principal():
        from .ui.principal import Principal
        w = Principal()
        ventanas.append(w)
        w.show()
        for v in ventanas[:-1]:
            v.close()

    if "--reinstalar" in argv or not instalar.marca_vigente():
        from .ui.arranque import Arranque
        a = Arranque()
        a.listo.connect(abrir_principal)
        ventanas.append(a)
        a.show()
        QTimer.singleShot(0, a.comenzar)
    else:
        abrir_principal()
    return app.exec()
