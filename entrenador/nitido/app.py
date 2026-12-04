"""Arranque de la aplicación Qt, ya dentro del venv."""
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import acceso, rutas
from .registro import log
from .ui import estilo


def main(argv):
    app = QApplication(argv)
    app.setApplicationName("Nítido Entrenador")
    app.setDesktopFileName(acceso.NOMBRE)
    app.setWindowIcon(QIcon(str(rutas.RECURSOS / "icono.svg")))
    estilo.aplicar(app)
    log("Nítido Entrenador abierto")
    from .ui.ventana import Ventana
    w = Ventana()
    w.showMaximized()
    if "--autoprueba" in argv:
        w.autoprueba(cerrar_al_terminar=True)
    return app.exec()
