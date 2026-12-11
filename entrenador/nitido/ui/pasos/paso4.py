"""Paso 4: probar la mejor vuelta sobre una carpeta de fotos y comparar antes/después
(lado a lado o con deslizador). También guarda los resultados a resolución completa."""
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QSlider, QStackedWidget, QVBoxLayout, QWidget)

from ... import fotos, rutas
from ...registro import log
from ..comunes import aviso, mensaje, Imagen, Segmentado, caja_tarjeta, con_pie, encabezado, transparente
from ..estilo import con_clase, etiqueta

MINI = QSize(110, 74)


def _qimage(arr):
    h, w = arr.shape[:2]
    return QImage(arr.tobytes(), w, h, 3 * w, QImage.Format_RGB888).copy()


class Aplicador(QThread):
    """Carga la mejor vuelta y aplica el modelo a la foto pedida (o a toda la carpeta, al guardar)."""
    listo = Signal(int, QImage, QImage, str)
    avance = Signal(int, int)
    guardado = Signal(str)
    fallo = Signal(str)

    def __init__(self, carpeta_proyecto):
        super().__init__()
        self.carpeta = Path(carpeta_proyecto)
        self.pedido = None
        self.lote = None
        self.net = None

    def pedir(self, i, ruta, fuerza):
        self.pedido = (i, ruta, fuerza)
        if not self.isRunning():
            self.start()

    def guardar_todo(self, rutas_fotos, destino, fuerza):
        self.lote = (rutas_fotos, Path(destino), fuerza)
        if not self.isRunning():
            self.start()

    def _modelo(self):
        import torch

        from ... import modelo as M
        if self.net is None:
            cuda = torch.cuda.is_available() and not rutas.leer_config().get("usar_cpu")
            self.disp = "cuda" if cuda else "cpu"
            self.net, self.datos = M.cargar(self.carpeta / "modelo" / "mejor.pt", self.disp)
        return self.net

    def run(self):
        import cv2
        import numpy as np
        from PIL import Image

        from ... import aplicar, preparar
        try:
            while self.pedido or self.lote:
                net = self._modelo()
                lado = int(self.datos.get("lado", 1024))
                if self.pedido:
                    i, ruta, fuerza = self.pedido
                    self.pedido = None
                    rgb = preparar.leer_rgb(ruta)
                    out = aplicar.aplicar(net, rgb, lado, self.disp, fuerza)
                    s = 1600 / max(rgb.shape[:2])
                    if s < 1:
                        tam = (round(rgb.shape[1] * s), round(rgb.shape[0] * s))
                        rgb, out = (cv2.resize(z, tam, interpolation=cv2.INTER_AREA) for z in (rgb, out))
                    self.listo.emit(i, _qimage(np.ascontiguousarray(rgb)), _qimage(np.ascontiguousarray(out)), self.disp)
                elif self.lote:
                    lista, destino, fuerza = self.lote
                    self.lote = None
                    destino.mkdir(parents=True, exist_ok=True)
                    for k, ruta in enumerate(lista, start=1):
                        rgb = preparar.leer_rgb(ruta)
                        out = aplicar.aplicar(net, rgb, lado, self.disp, fuerza)
                        Image.fromarray(out).save(destino / (Path(ruta).stem + ".jpg"), quality=95, subsampling=0)
                        self.avance.emit(k, len(lista))
                    self.guardado.emit(str(destino))
        except Exception as e:  # noqa: BLE001
            self.fallo.emit(f"{e.__class__.__name__}: {e}")


class Deslizador(QWidget):
    """Una sola foto: a la izquierda de la línea el antes, a la derecha el después. Se arrastra."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(320)
        self.a = self.d = None
        self.x = 0.5
        self.setCursor(Qt.SplitHCursor)

    def poner(self, a, d):
        self.a, self.d = a, d
        self.update()

    def _mover(self, e):
        self.x = min(1, max(0, e.position().x() / max(1, self.width())))
        self.update()

    mousePressEvent = mouseMoveEvent = _mover

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(205, 212, 224, 140))
        p.drawRoundedRect(self.rect(), 12, 12)
        if self.a is None or self.d is None:
            p.setPen(QColor("#5F6775"))
            p.drawText(self.rect(), Qt.AlignCenter, "Elige una foto")
            return
        img = self.a.size().scaled(self.size(), Qt.KeepAspectRatio)
        r = self.rect()
        x0, y0 = (r.width() - img.width()) // 2, (r.height() - img.height()) // 2
        destino = r.adjusted(x0, y0, -x0, -y0)
        corte = x0 + int(img.width() * self.x)
        p.drawImage(destino, self.a)
        p.setClipRect(corte, 0, r.width() - corte, r.height())
        p.drawImage(destino, self.d)
        p.setClipping(False)
        p.setPen(QPen(QColor("#1B1F27"), 2))
        p.drawLine(corte, destino.top(), corte, destino.bottom())
        p.setBrush(QColor("#1B1F27"))
        p.drawEllipse(corte - 14, r.height() // 2 - 14, 28, 28)
        p.setPen(QColor("white"))
        p.drawText(corte - 14, r.height() // 2 - 14, 28, 28, Qt.AlignCenter, "⇆")


class Paso4(QWidget):
    cambio = Signal()
    siguiente = Signal()

    def __init__(self):
        super().__init__()
        transparente(self)
        self.p = None
        self.lista = []
        self.aplicador = None
        self.cargador = fotos.Cargador(self)
        self.cargador.lista.connect(self._mini_lista)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(18)
        cab, der = encabezado(4, "Probar en una carpeta de fotos")
        self.vista = Segmentado(["Lado a lado", "Deslizador"])
        self.vista.cambio.connect(lambda i: self.pila.setCurrentIndex(i))
        der.addWidget(self.vista)
        self.t_modelo = etiqueta("Modelo: ninguno todavía", "tag")
        der.addWidget(self.t_modelo)
        b = QPushButton("Carpeta de prueba…")
        b.clicked.connect(self._elegir)
        der.addWidget(b)
        v.addWidget(cab)

        card, c = caja_tarjeta()
        self.pila = QStackedWidget()
        self.pila.setObjectName("transparente")
        lado = transparente(QWidget())
        fila = QGridLayout(lado)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(12)
        self.i_antes = Imagen("Elige una carpeta de prueba", 320)
        self.i_despues = Imagen("El resultado aparece cuando haya un modelo entrenado (paso 3)", 320)
        w, self.pie = con_pie(self.i_antes, "Antes")
        fila.addWidget(w, 0, 0)
        w, self.pie_d = con_pie(self.i_despues, "Después (modelo)")
        fila.addWidget(w, 0, 1)
        self.pila.addWidget(lado)
        self.desl = Deslizador()
        self.pila.addWidget(self.desl)
        c.addWidget(self.pila, 1)
        v.addWidget(card, 6)

        self.tira = QListWidget()
        self.tira.setObjectName("tira")
        self.tira.setViewMode(QListView.IconMode)
        self.tira.setFlow(QListView.LeftToRight)
        self.tira.setWrapping(False)
        self.tira.setIconSize(MINI)
        self.tira.setGridSize(QSize(MINI.width() + 20, MINI.height() + 20))
        self.tira.setFixedHeight(MINI.height() + 44)
        self.tira.setMovement(QListView.Static)
        self.tira.currentRowChanged.connect(self._mostrar)
        v.addWidget(self.tira)

        abajo = QHBoxLayout()
        abajo.setSpacing(16)
        abajo.addWidget(QLabel("Fuerza del efecto"))
        self.fuerza = QSlider(Qt.Horizontal)
        self.fuerza.setRange(0, 150)
        self.fuerza.setValue(100)
        self.fuerza.setFixedWidth(240)
        self.t_fuerza = etiqueta("100 %", "lbl")
        self.fuerza.valueChanged.connect(lambda x: self.t_fuerza.setText(f"{x} %"))
        self.fuerza.sliderReleased.connect(lambda: self._mostrar(self.tira.currentRow()))
        abajo.addWidget(self.fuerza)
        abajo.addWidget(self.t_fuerza)
        self.t_estado = etiqueta("", "lbl")
        abajo.addWidget(self.t_estado)
        abajo.addStretch(1)
        self.b_guardar = QPushButton("Guardar resultados en…")
        self.b_guardar.clicked.connect(self._guardar)
        abajo.addWidget(self.b_guardar)
        b_sig = con_clase(QPushButton("Siguiente: mandar al teléfono"), "pri")
        b_sig.clicked.connect(self.siguiente.emit)
        abajo.addWidget(b_sig)
        v.addLayout(abajo)

    def set_proyecto(self, p):
        self.p = p
        self.modelo_cambio()
        self.recargar()

    def hay_modelo(self):
        return bool(self.p) and (self.p.ruta / "modelo" / "mejor.pt").exists()

    def modelo_cambio(self):
        """La mejor vuelta cambió: se vuelve a cargar al pedir la siguiente foto."""
        if self.aplicador is not None:
            self.aplicador.wait()  # sin límite: soltarlo mientras corre cierra la app
        self.aplicador = None
        from ... import instalar
        instalar.soltar_memoria_tarjeta()
        if self.hay_modelo():
            import json
            try:
                h = json.loads((self.p.ruta / "modelo" / "historial.json").read_text())["parecido"]
                i = max(range(len(h)), key=lambda k: h[k])
                self.t_modelo.setText(f"Modelo: vuelta {i + 1} (mejor, {h[i]:.0f} %)")
            except (OSError, ValueError, KeyError):
                self.t_modelo.setText("Modelo: mejor vuelta")
        else:
            self.t_modelo.setText("Modelo: ninguno todavía")
        self.b_guardar.setEnabled(self.hay_modelo())
        self.fuerza.setEnabled(self.hay_modelo())

    def _elegir(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta con fotos para probar",
                                             self.p.carpeta_prueba or str(Path.home()))
        if d:
            self.p.carpeta_prueba = d
            log(f"carpeta de prueba: {d}")
            self.cambio.emit()
            self.recargar()

    def recargar(self):
        self.cargador.cancelar()
        self.tira.clear()
        self.lista = list(fotos.listar(self.p.carpeta_prueba).values()) if self.p else []
        vacio = QPixmap(MINI)
        vacio.fill(Qt.transparent)
        for i, ruta in enumerate(self.lista):
            it = QListWidgetItem(QIcon(vacio), "")
            it.setToolTip(ruta.name)
            self.tira.addItem(it)
            self.cargador.pedir(("mini", i), ruta, 240)
        if self.lista:
            self.tira.setCurrentRow(0)
        else:
            self.i_antes.quitar("Elige una carpeta de prueba" if not (self.p and self.p.carpeta_prueba)
                                else "No hay fotos en esa carpeta")
            self.pie.setText("Antes")

    def _mostrar(self, fila):
        if not (0 <= fila < len(self.lista)):
            return
        if not self.hay_modelo():
            self.cargador.pedir(("grande", fila), self.lista[fila], 1600)
            return
        if self.aplicador is None:
            self.aplicador = Aplicador(self.p.ruta)
            self.aplicador.listo.connect(self._resultado)
            self.aplicador.fallo.connect(lambda t: (self.t_estado.setText("error: " + t), log("probar: " + t)))
            self.aplicador.avance.connect(lambda k, n: self.t_estado.setText(f"guardando {k} de {n}…"))
            self.aplicador.guardado.connect(self._guardado)
        self.t_estado.setText("aplicando el modelo…")
        self.aplicador.pedir(fila, self.lista[fila], self.fuerza.value() / 100)

    def _resultado(self, i, a, d, disp):
        if i != self.tira.currentRow():
            return
        self.i_antes.poner(a)
        self.i_despues.poner(d)
        self.desl.poner(a, d)
        self.pie.setText(f"Antes · {self.lista[i].name}")
        self.pie_d.setText(f"Después (modelo) · fuerza {self.fuerza.value()} %")
        self.t_estado.setText(f"listo · en {'la tarjeta' if disp == 'cuda' else 'el procesador'}")

    def _mini_lista(self, clave, img, tam):
        tipo, i = clave
        if tipo == "mini":
            it = self.tira.item(i)
            if it is not None and not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))
        elif i == self.tira.currentRow() and not self.hay_modelo():
            self.i_antes.poner(img)
            self.pie.setText(f"Antes · {self.lista[i].name}" + (f" · {tam[0]}×{tam[1]}" if tam and tam[0] else ""))

    def _guardar(self):
        if not self.lista:
            mensaje(self, "Guardar", "Primero elige una carpeta de prueba.")
            return
        d = QFileDialog.getExistingDirectory(self, "¿Dónde guardo los resultados?", str(Path.home()))
        if d:
            if Path(d).resolve() == Path(self.p.carpeta_prueba).resolve():
                aviso(self, "Guardar", "Elige otra carpeta para no reemplazar tus originales.")
                return
            if self.aplicador is None:
                self._mostrar(self.tira.currentRow())
            self.aplicador.guardar_todo(self.lista, d, self.fuerza.value() / 100)

    def _guardado(self, d):
        self.t_estado.setText(f"resultados guardados en {d}")
        log(f"resultados de prueba guardados en {d}")
