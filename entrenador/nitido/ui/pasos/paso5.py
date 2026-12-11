"""Paso 5: convertir para la NPU del Poco F7 y mandar por Wi-Fi. Solo al pulsar «Mandar al teléfono».
Si la conversión falla o la comparación sale mal, no se manda nada y se dice por qué."""
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from ...registro import log
from ..comunes import aviso, Imagen, caja_tarjeta, con_pie, encabezado, transparente
from ..estilo import AZUL, GRIS, NARANJA, ROJO, VERDE, con_clase, etiqueta

FILAS = [("exportar", "Exportar ONNX", "opset 17 · entrada fija"),
         ("cuantizar", "Cuantizar con calibración", "fotos tuyas · activaciones 16 bits, pesos 8 por canal"),
         ("comparar", "Comparar contra el ONNX original", "si se aleja demasiado, no se manda nada"),
         ("compilar", "Compilar para la NPU", "QAIRT 2.42.0.251225 · v73 · SoC 43 · O3 (si falla, O2)"),
         ("empaquetar", "Empaquetar", "mi_edicion.bin + mi_edicion_ctx.onnx + mi_edicion_ctx.onnx.json"),
         ("enviar", "Enviar por Wi-Fi", "solo mientras el aviso con el QR esté abierto")]
SIMBOLOS = {"espera": ("○", GRIS), "trabajo": ("…", AZUL), "ok": ("✓", VERDE), "error": ("✕", ROJO),
            "omitido": ("–", GRIS)}


class Hilo(QThread):
    """Corre una función larga (instalar SDK o convertir) fuera de la ventana."""
    texto = Signal(str)
    paso = Signal(str, str, str)
    progreso = Signal(int, int)
    terminado = Signal(object, str)

    def __init__(self, que, carpeta=None):
        super().__init__()
        self.que, self.carpeta = que, carpeta

    def run(self):
        from ... import convertir
        from ...convertir import sdk
        try:
            if self.que == "sdk":
                sdk.instalar(self.texto.emit, lambda h, t: self.progreso.emit(h // 1_000_000, max(t // 1_000_000, 1)))
                self.terminado.emit(True, "")
            else:
                r = convertir.convertir(self.carpeta, self.texto.emit, lambda k, e, t="": self.paso.emit(k, e, t))
                self.terminado.emit(str(r), "")
        except Exception as e:  # noqa: BLE001
            self.terminado.emit(None, str(e))


class Fila(QWidget):
    def __init__(self, titulo, detalle):
        super().__init__()
        transparente(self)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 7, 0, 7)
        self.ico = QLabel()
        self.ico.setFixedWidth(26)
        self.ico.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        h.addWidget(self.ico)
        v = QVBoxLayout()
        v.setSpacing(2)
        self.titulo = etiqueta(titulo, "fuerte")
        self.det = etiqueta(detalle, "lbl", ajustar=True)
        v.addWidget(self.titulo)
        v.addWidget(self.det)
        h.addLayout(v, 1)
        self.base = detalle
        self.poner("espera")

    def poner(self, estado, texto=""):
        s, c = SIMBOLOS[estado]
        self.ico.setText(f'<span style="color:{c};font-size:17px;font-weight:700">{s}</span>')
        self.titulo.setStyleSheet(f"color:{GRIS};" if estado in ("espera", "omitido") else "")
        self.det.setText(texto or self.base)


class EnvioWifi(QDialog):
    """Comparte los 3 archivos solo mientras este aviso está abierto. El servidor corre en su propio
    hilo y avisa por señales (Qt solo deja tocar la ventana desde su hilo)."""
    linea = Signal(str)
    todo_bajado = Signal()

    def __init__(self, padre, carpeta):
        super().__init__(padre)
        from pathlib import Path

        from ... import enviar
        self.setWindowTitle("Mandar por Wi-Fi")
        self.resize(640, 560)
        v = QVBoxLayout(self)
        archivos = sorted(Path(carpeta).glob("mi_edicion*"))
        self.linea.connect(self._log)
        self.srv = enviar.Servidor(archivos, "mi_edicion", self.linea.emit)
        self.srv.al_terminar = self.todo_bajado.emit
        fila = QHBoxLayout()
        qr = QLabel()
        qr.setPixmap(QPixmap.fromImage(QImage.fromData(enviar.qr_png(self.srv.url))).scaled(
            260, 260, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        fila.addWidget(qr)
        textos = QVBoxLayout()
        textos.addWidget(etiqueta("Abre Nítido › Modelos › Recibir por Wi-Fi y escanea este código.", None, ajustar=True))
        textos.addWidget(etiqueta(f"El teléfono tiene que estar en la misma red Wi-Fi. Bajará {len(archivos)} archivos y "
                                  "comprobará su huella sha256.", "lbl", ajustar=True))
        textos.addWidget(etiqueta("Solo se comparte mientras este aviso esté abierto, y la clave sirve una vez.",
                                  "lbl", ajustar=True))
        url = etiqueta(self.srv.url, "lbl", ajustar=True, seleccionable=True)
        textos.addWidget(url)
        textos.addStretch(1)
        fila.addLayout(textos, 1)
        v.addLayout(fila)
        self.reg = QPlainTextEdit()
        self.reg.setReadOnly(True)
        v.addWidget(self.reg, 1)
        b = con_clase(QPushButton("Dejar de compartir"), "peligro")
        b.clicked.connect(self.close)
        v.addWidget(b, 0, Qt.AlignRight)

    def _log(self, t):
        log("wifi: " + t)
        self.reg.appendPlainText(t)

    def closeEvent(self, e):
        self.srv.detener()
        super().closeEvent(e)


class Paso5(QWidget):
    cambio = Signal()
    siguiente = Signal()

    def __init__(self):
        super().__init__()
        transparente(self)
        self.p = None
        self.hilo = None
        self.viejos = []
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(18)
        cab, der = encabezado(5, "Mandar al teléfono")
        der.addWidget(etiqueta("Poco F7 · SM8735 · HTP v73 (perfil 8 Gen 2)", "tag"))
        v.addWidget(cab)

        card, c = caja_tarjeta()
        fila = QGridLayout()
        fila.setSpacing(12)
        self.imgs = []
        for col, (texto, pie) in enumerate((("ONNX original", "ONNX original (decimales completos)"),
                                            ("Cuantizado para la NPU", "Cuantizado (simulado en la PC)"),
                                            ("Mapa de diferencia ×10", "Diferencia aumentada ×10"))):
            im = Imagen(texto, 190)
            w, _ = con_pie(im, pie)
            self.imgs.append(im)
            fila.addWidget(w, 0, col)
        c.addLayout(fila, 1)
        v.addWidget(card, 3)

        abajo = QHBoxLayout()
        abajo.setSpacing(16)
        card, c = caja_tarjeta((20, 16, 20, 16), 0)
        c.addWidget(etiqueta("Conversión", "h2"))
        self.filas = {}
        for clave, t, d in FILAS:
            self.filas[clave] = Fila(t, d)
            c.addWidget(self.filas[clave])
        c.addStretch(1)
        self.motivo = etiqueta("Si un paso falla o la comparación sale mal, no se manda nada y aquí verás el motivo.",
                               "lbl", ajustar=True)
        c.addWidget(self.motivo)
        abajo.addWidget(card, 1)

        derecha = QVBoxLayout()
        derecha.setSpacing(16)
        card, c = caja_tarjeta((20, 14, 20, 14), 6)
        t = QHBoxLayout()
        t.addWidget(etiqueta("SDK de Qualcomm (QAIRT 2.42.0.251225)", "h2"))
        t.addStretch(1)
        self.b_sdk = QPushButton("Instalar SDK")
        self.b_sdk.setMinimumHeight(36)
        self.b_sdk.clicked.connect(self._instalar_sdk)
        t.addWidget(self.b_sdk)
        c.addLayout(t)
        self.t_sdk = etiqueta("", "lbl", ajustar=True)
        c.addWidget(self.t_sdk)
        self.barra_sdk = QProgressBar()
        self.barra_sdk.setTextVisible(False)
        self.barra_sdk.hide()
        c.addWidget(self.barra_sdk)
        derecha.addWidget(card)
        card, c = caja_tarjeta((20, 14, 20, 14), 8)
        c.addWidget(etiqueta("Registro", "h2"))
        self.reg = QPlainTextEdit()
        self.reg.setReadOnly(True)
        self.reg.setMaximumBlockCount(3000)
        c.addWidget(self.reg, 1)
        self.b_mandar = con_clase(QPushButton("Mandar al teléfono"), "pri")
        self.b_mandar.setMinimumHeight(52)
        self.b_mandar.clicked.connect(self._mandar)
        c.addWidget(self.b_mandar)
        derecha.addWidget(card, 1)
        abajo.addLayout(derecha, 1)
        v.addLayout(abajo, 5)

    def set_proyecto(self, p):
        self.p = p
        self.actualizar()

    def actualizar(self):
        from ...convertir import sdk
        e = sdk.estado()
        if e["listo"]:
            self.t_sdk.setText(f'<span style="color:{VERDE}">✓ Instalado y probado</span> · huella sha256 '
                               f'{(e["sha256"] or "?")[:16]}…')
            self.b_sdk.hide()
        else:
            faltan = [n for k, n in (("sdk", "el SDK"), ("python310", "su Python 3.10"), ("venv_sdk", "su entorno"),
                                     ("libcxx", "libc++ del sistema")) if not e[k]]
            self.t_sdk.setText("Falta: " + ", ".join(faltan) + ". Se descarga solo (más de 1 GB), sin cuenta.")
            self.b_sdk.show()
        hay = bool(self.p) and (self.p.ruta / "modelo" / "mejor.pt").exists()
        self.b_mandar.setEnabled(hay and self.hilo is None)
        self.b_mandar.setToolTip("" if hay else "Primero entrena un modelo (paso 3)")

    def _retirar(self):
        """El hilo avisa al final de su trabajo y puede seguir vivo un instante: se guarda hasta que acabe
        (si se suelta antes, Qt cierra la app)."""
        h, self.hilo = self.hilo, None
        if h is not None and h not in self.viejos:
            self.viejos.append(h)
            h.finished.connect(self._purgar)

    def _purgar(self):
        QTimer.singleShot(200, lambda: setattr(self, "viejos", [x for x in self.viejos if not x.isFinished()]))

    def detener(self):
        for h in [self.hilo] + list(self.viejos):
            if h is not None:
                h.wait()

    def _log(self, t):
        self.reg.appendPlainText(t)
        log("npu: " + t)

    def _instalar_sdk(self):
        self.b_sdk.setEnabled(False)
        self.barra_sdk.show()
        self.hilo = Hilo("sdk")
        self.hilo.texto.connect(self._log)
        self.hilo.progreso.connect(lambda h, t: (self.barra_sdk.setRange(0, t), self.barra_sdk.setValue(h)))
        self.hilo.terminado.connect(self._sdk_listo)
        self.hilo.start()

    def _sdk_listo(self, ok, error):
        self._retirar()
        self.b_sdk.setEnabled(True)
        self.barra_sdk.hide()
        if not ok:
            self._log("ERROR: " + error)
            aviso(self, "SDK de Qualcomm", error)
        self.actualizar()

    def _mandar(self):
        for f in self.filas.values():
            f.poner("espera")
        for im in self.imgs:
            im.quitar("…")
        self.motivo.setText("Convirtiendo…")
        self.motivo.setStyleSheet("")
        self.b_mandar.setEnabled(False)
        self.hilo = Hilo("convertir", self.p.ruta)
        self.hilo.texto.connect(self._log)
        self.hilo.paso.connect(self._paso)
        self.hilo.terminado.connect(self._convertido)
        self.hilo.start()

    def _paso(self, clave, estado, texto):
        self.filas[clave].poner(estado, texto)
        if clave == "comparar" and estado in ("ok", "error"):
            carpeta = self.p.ruta / "npu" / "comparacion"
            for im, n in zip(self.imgs, ("onnx", "npu", "diferencia")):
                im.poner(QImage(str(carpeta / f"{n}.png")))

    def _convertido(self, destino, error):
        self._retirar()
        self.actualizar()
        if not destino or destino == "None":
            for f in self.filas.values():
                if "…" in f.ico.text():
                    f.poner("error")
            self.motivo.setText(f"No se mandó nada: {error}")
            self.motivo.setStyleSheet(f"color:{ROJO};")
            self._log("ERROR: " + error)
            return
        self.motivo.setText(f"Listo en {destino}")
        self.filas["enviar"].poner("trabajo", "esperando al teléfono…")
        d = EnvioWifi(self, destino)
        d.todo_bajado.connect(lambda: self.filas["enviar"].poner("ok", "el teléfono bajó los 3 archivos"))
        d.finished.connect(lambda _: self.filas["enviar"].poner(
            "ok" if d.srv.usado else "espera", "el teléfono bajó los 3 archivos" if d.srv.usado else ""))
        d.show()


__all__ = ["Paso5", "NARANJA"]
