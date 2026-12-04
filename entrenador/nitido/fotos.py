"""Leer fotos sin cargarlas completas: listar carpetas, emparejar antes/después por nombre y
sacar versiones chicas para mostrar. Las versiones chicas se hacen fuera del hilo de la ventana."""
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QImageIOHandler, QImageReader, QPainter, QTransform

EXTENSIONES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}


def listar(carpeta):
    """{nombre sin extensión en minúsculas: ruta} de las fotos de una carpeta (sin subcarpetas)."""
    if not carpeta:
        return {}
    c = Path(carpeta)
    if not c.is_dir():
        return {}
    return {f.stem.lower(): f for f in sorted(c.iterdir()) if f.is_file() and f.suffix.lower() in EXTENSIONES}


def emparejar(carpeta_antes, carpeta_despues):
    """Pares por nombre de archivo: (pares [(nombre, antes, después)], solo_antes, solo_después)."""
    a, d = listar(carpeta_antes), listar(carpeta_despues)
    comunes = sorted(set(a) & set(d))
    return ([(a[k].name, a[k], d[k]) for k in comunes],
            [a[k] for k in sorted(set(a) - set(d))], [d[k] for k in sorted(set(d) - set(a))])


def tamano(ruta):
    """(ancho, alto) como se ve la foto, ya girada según EXIF; sin leer los píxeles."""
    r = QImageReader(str(ruta))
    s = r.size()
    if not s.isValid():
        return None
    if r.transformation() & QImageIOHandler.TransformationRotate90:
        return s.height(), s.width()
    return s.width(), s.height()


def cargar(ruta, lado):
    """La foto reducida para que su lado mayor mida como mucho `lado`, ya girada según EXIF."""
    r = QImageReader(str(ruta))
    r.setAutoTransform(True)
    s = r.size()
    if s.isValid() and max(s.width(), s.height()) > lado:
        s.scale(QSize(lado, lado), Qt.KeepAspectRatio)
        r.setScaledSize(s)
    img = r.read()
    return img if not img.isNull() else None


def rellenar_cuadrado(img, rayado=True):
    """Solo para mostrar: la foto centrada en un cuadrado; el relleno se pinta rayado gris."""
    lado = max(img.width(), img.height())
    out = QImage(lado, lado, QImage.Format_RGB32)
    out.fill(QColor("#FFFFFF"))
    p = QPainter(out)
    if rayado:
        p.setPen(QColor("#E1E4E9"))
        paso = max(6, lado // 40)
        for x in range(-lado, lado, paso):
            p.drawLine(x, lado, x + lado, 0)
    p.drawImage((lado - img.width()) // 2, (lado - img.height()) // 2, img)
    p.end()
    return out


def variantes(img, espejo=True, giros=True):
    """Las variantes de aumento (giros de 90° y espejo), con su nombre."""
    salida = []
    for e in ([False, True] if espejo else [False]):
        base = img.mirrored(True, False) if e else img
        for g in ([0, 90, 180, 270] if giros else [0]):
            v = base.transformed(QTransform().rotate(g)) if g else base
            if e:
                nombre = "Espejo" + (f" + {g}°" if g else "")
            else:
                nombre = f"Giro {g}°" if g else "Original"
            salida.append((nombre, v))
    return salida


class _Tarea(QRunnable):
    def __init__(self, cargador, clave, ruta, lado):
        super().__init__()
        self.c, self.clave, self.ruta, self.lado = cargador, clave, ruta, lado

    def run(self):
        img = cargar(self.ruta, self.lado)
        tam = tamano(self.ruta)
        self.c.lista.emit(self.clave, img if img is not None else QImage(), tam or (0, 0))


class Cargador(QObject):
    """Pide fotos reducidas en segundo plano; avisa con `lista(clave, QImage, (ancho, alto) original)`."""
    lista = Signal(object, QImage, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max(2, QThreadPool.globalInstance().maxThreadCount() // 2))

    def pedir(self, clave, ruta, lado):
        self.pool.start(_Tarea(self, clave, ruta, lado))

    def cancelar(self):
        self.pool.clear()
