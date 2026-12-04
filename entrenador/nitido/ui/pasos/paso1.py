"""Paso 1: cargar pares antes/después. Al elegir las carpetas, el programa prepara todo solo en
segundo plano: empareja por nombre, alinea (corrige movimiento, giro leve y tamaño), rellena a
cuadrado y reduce. Lo que no se puede alinear con seguridad se aparta; nada se borra."""
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QListView, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from ... import fotos
from ...registro import log
from ..comunes import Imagen, caja_tarjeta, con_pie, encabezado, transparente
from ..estilo import AZUL, GRIS, NARANJA, ROJO, VERDE, con_clase, etiqueta

MINIATURA = QSize(150, 100)
COLORES = {"ok": VERDE, "corregido": AZUL, "apartado": NARANJA, "sin_pareja": ROJO, "pendiente": GRIS}


class Preparador(QThread):
    avance = Signal(int, int, dict)
    listo = Signal(dict)
    fallo = Signal(str)

    def __init__(self, carpeta, pares, lado):
        super().__init__()
        self.carpeta, self.pares, self.lado = carpeta, pares, lado
        self._cancelar = False

    def cancelar(self):
        self._cancelar = True

    def run(self):
        from ... import preparar
        try:
            idx = preparar.preparar_todo(self.carpeta, [(n, str(a), str(d)) for n, a, d in self.pares], self.lado,
                                         lambda i, t, e: self.avance.emit(i, t, e), lambda: self._cancelar)
            if not self._cancelar:
                self.listo.emit(idx)
        except Exception as e:  # noqa: BLE001
            self.fallo.emit(f"{e.__class__.__name__}: {e}")


class Paso1(QWidget):
    cambio = Signal()
    siguiente = Signal()
    preparados = Signal(dict)

    def __init__(self):
        super().__init__()
        transparente(self)
        self.p = None
        self.pares = []
        self.filas = []
        self.estados = {}
        self.indice = None
        self.trabajo = None
        self.cargador = fotos.Cargador(self)
        self.cargador.lista.connect(self._foto_lista)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(18)
        cab, der = encabezado(1, "Cargar pares antes / después")
        self.b_antes = QPushButton("Carpeta «antes»…")
        self.b_despues = QPushButton("Carpeta «después»…")
        self.b_antes.clicked.connect(lambda: self._elegir("antes"))
        self.b_despues.clicked.connect(lambda: self._elegir("despues"))
        der.addWidget(self.b_antes)
        der.addWidget(self.b_despues)
        v.addWidget(cab)

        card, c = caja_tarjeta()
        fila = QGridLayout()
        fila.setSpacing(12)
        self.img_antes = Imagen("Elige la carpeta «antes»", 300)
        self.img_despues = Imagen("Elige la carpeta «después»", 300)
        w1, self.pie_antes = con_pie(self.img_antes, "Antes")
        w2, self.pie_despues = con_pie(self.img_despues, "Después (tu edición)")
        fila.addWidget(w1, 0, 0)
        fila.addWidget(w2, 0, 1)
        c.addLayout(fila, 1)
        abajo = QHBoxLayout()
        self.estado_par = etiqueta("", None, ajustar=True)
        abajo.addWidget(self.estado_par, 1)
        self.b_pareja = QPushButton("Elegir otra pareja…")
        self.b_pareja.setMinimumHeight(36)
        self.b_pareja.setToolTip("Si el «después» no corresponde a este «antes», elige el archivo correcto")
        self.b_pareja.clicked.connect(self._elegir_pareja)
        abajo.addWidget(self.b_pareja)
        c.addLayout(abajo)
        v.addWidget(card, 5)

        self.tira = QListWidget()
        self.tira.setObjectName("tira")
        self.tira.setViewMode(QListView.IconMode)
        self.tira.setIconSize(MINIATURA)
        self.tira.setGridSize(QSize(MINIATURA.width() + 30, MINIATURA.height() + 66))
        self.tira.setResizeMode(QListView.Adjust)
        self.tira.setMovement(QListView.Static)
        self.tira.setWordWrap(True)
        self.tira.setUniformItemSizes(True)
        self.tira.currentRowChanged.connect(self._mostrar)
        v.addWidget(self.tira, 4)

        abajo = QHBoxLayout()
        self.resumen = etiqueta("", None)
        abajo.addWidget(self.resumen, 1)
        self.b_sig = con_clase(QPushButton("Siguiente: aumentos"), "pri")
        self.b_sig.clicked.connect(self.siguiente.emit)
        abajo.addWidget(self.b_sig)
        v.addLayout(abajo)

    # ---------- proyecto ----------
    def set_proyecto(self, p):
        self.p = p
        self.recargar()

    def _elegir(self, cual):
        actual = getattr(self.p, f"carpeta_{cual}") or str(Path.home())
        titulo = "Carpeta con las fotos originales (antes)" if cual == "antes" else \
            "Carpeta con tus fotos editadas (después)"
        d = QFileDialog.getExistingDirectory(self, titulo, actual)
        if d:
            setattr(self.p, f"carpeta_{cual}", d)
            if cual == "despues":
                self.p.parejas = {}
            log(f"carpeta «{cual}»: {d}")
            self.cambio.emit()
            self.recargar()

    def _elegir_pareja(self):
        f = self.filas[self.tira.currentRow()] if 0 <= self.tira.currentRow() < len(self.filas) else None
        if not f or f["antes"] is None:
            return
        ruta, _ = QFileDialog.getOpenFileName(self, f"Pareja de {f['antes'].name}",
                                              self.p.carpeta_despues or str(Path.home()),
                                              "Fotos (*.jpg *.jpeg *.png *.tif *.tiff *.webp *.bmp)")
        if ruta:
            self.p.parejas[f["antes"].name] = ruta
            log(f"pareja elegida a mano: {f['antes'].name} → {ruta}")
            self.cambio.emit()
            self.recargar()

    def _emparejar(self):
        p = self.p
        pares, solo_a, solo_d = fotos.emparejar(p.carpeta_antes, p.carpeta_despues)
        manual = {k: Path(v) for k, v in (p.parejas or {}).items() if Path(v).is_file()}
        pares = [(n, a, manual.get(a.name, d)) for n, a, d in pares]
        usados = {str(d) for _, _, d in pares}
        for a in list(solo_a):
            if a.name in manual:
                pares.append((a.name, a, manual[a.name]))
                usados.add(str(manual[a.name]))
                solo_a.remove(a)
        solo_d = [d for d in solo_d if str(d) not in usados]
        pares.sort(key=lambda t: t[0].lower())
        return pares, solo_a, solo_d

    def recargar(self):
        if self.trabajo:
            self.trabajo.cancelar()
            self.trabajo.wait(5000)
            self.trabajo = None
        self.cargador.cancelar()
        self.tira.clear()
        self.items, self.filas, self.estados, self.indice = {}, [], {}, None
        p = self.p
        if p and p.carpeta_antes and p.carpeta_despues:
            self.pares, solo_a, solo_d = self._emparejar()
        else:
            self.pares, solo_a, solo_d = [], [], []
        for i, (nombre, a, d) in enumerate(self.pares):
            it = QListWidgetItem(self._icono_vacio(), f"{nombre}\npreparando…")
            it.setToolTip(f"{a}\n{d}")
            it.setForeground(QColor(GRIS))
            self.tira.addItem(it)
            self.filas.append({"tipo": "par", "antes": a, "despues": d, "nombre": nombre, "item": it})
            self.cargador.pedir(("mini", i), a, 300)
        for ruta in solo_a + solo_d:
            es_antes = ruta in solo_a
            it = QListWidgetItem(self._icono_vacio(), f"{ruta.name}\nfalta {'«después»' if es_antes else '«antes»'}")
            it.setForeground(QColor(ROJO))
            it.setToolTip(f"{ruta}\nNo encontré su pareja con el mismo nombre." +
                          ("\nPuedes elegirla con «Elegir otra pareja…»." if es_antes else ""))
            self.tira.addItem(it)
            self.filas.append({"tipo": "sin_pareja", "antes": ruta if es_antes else None,
                               "despues": None if es_antes else ruta, "nombre": ruta.name, "item": it})
            self.cargador.pedir(("mini", len(self.filas) - 1), ruta, 300)
        self.sin_pareja = len(solo_a) + len(solo_d)
        self.b_sig.setEnabled(False)
        if self.pares:
            self.tira.setCurrentRow(0)
            self.trabajo = Preparador(p.ruta, self.pares, int(p.entreno.get("lado", 1024)))
            self.trabajo.avance.connect(self._avance)
            self.trabajo.listo.connect(self._listo)
            self.trabajo.fallo.connect(self._fallo)
            self.trabajo.start()
            self.resumen.setText(f"Preparando 0 de {len(self.pares)}…")
            log(f"preparando {len(self.pares)} pares a {p.entreno.get('lado', 1024)}×{p.entreno.get('lado', 1024)}")
        else:
            if self.filas:
                self.tira.setCurrentRow(0)
            self.img_antes.quitar("Elige la carpeta «antes»" if not (p and p.carpeta_antes) else "Sin pares todavía")
            self.img_despues.quitar("Elige la carpeta «después»" if not (p and p.carpeta_despues) else "")
            self.pie_antes.setText("Antes")
            self.pie_despues.setText("Después (tu edición)")
            self.estado_par.setText("")
            self.resumen.setText("Elige las dos carpetas. Los pares se encuentran por nombre de archivo."
                                 if not (p and p.carpeta_antes and p.carpeta_despues) else
                                 f'<span style="color:{ROJO}">No hay ningún par con el mismo nombre en las dos '
                                 f'carpetas.</span>')

    def _icono_vacio(self):
        pm = QPixmap(MINIATURA)
        pm.fill(Qt.transparent)
        return QIcon(pm)

    # ---------- preparación ----------
    def _avance(self, i, total, e):
        self.estados[e["antes"]] = e
        fila = next((f for f in self.filas if f["tipo"] == "par" and str(f["antes"]) == e["antes"]), None)
        if fila:
            self._pintar_fila(fila, e)
        self.resumen.setText(f"Preparando {i} de {total}…")
        if fila and self.filas.index(fila) == self.tira.currentRow():
            self._mostrar(self.tira.currentRow())

    def _pintar_fila(self, fila, e):
        texto = {"ok": "Alineado", "corregido": "Corregido solo", "apartado": "Apartado"}.get(e["estado"], e["estado"])
        fila["item"].setToolTip(f"{fila['antes']}\n{fila['despues']}\n{e['detalle']}")
        fila["item"].setText(f"{fila['nombre']}\n{texto}")
        fila["item"].setForeground(QColor(COLORES.get(e["estado"], GRIS)))

    def _listo(self, idx):
        self.indice = idx
        self.trabajo = None
        pares = idx["pares"]
        n = {k: sum(1 for e in pares if e["estado"] == k) for k in ("ok", "corregido", "apartado")}
        partes = [f"<b>{len(pares)}</b> pares", f'<span style="color:{VERDE}">{n["ok"]} alineados</span>']
        if n["corregido"]:
            partes.append(f'<span style="color:{AZUL}">{n["corregido"]} corregidos solos</span>')
        if n["apartado"]:
            partes.append(f'<span style="color:{NARANJA}">{n["apartado"]} apartados</span>')
        if self.sin_pareja:
            partes.append(f'<span style="color:{ROJO}">{self.sin_pareja} sin pareja</span>')
        self.resumen.setText(" · ".join(partes) + f'  <span style="color:{GRIS}">· todo se corrige solo; nada se '
                                                  f'borra de tus carpetas</span>')
        utiles = n["ok"] + n["corregido"]
        self.b_sig.setEnabled(utiles > 0)
        if 0 < utiles < 10:
            self.resumen.setText(self.resumen.text() + f'<br><span style="color:{NARANJA}">Con menos de 10 pares el '
                                                       f'resultado puede salir pobre; puedes entrenar igual.</span>')
        log(f"preparación lista: {n['ok']} alineados, {n['corregido']} corregidos, {n['apartado']} apartados, "
            f"{self.sin_pareja} sin pareja")
        self.preparados.emit(idx)

    def _fallo(self, texto):
        self.trabajo = None
        self.resumen.setText(f'<span style="color:{ROJO}">No se pudo preparar: {texto}</span>')
        log("preparación falló: " + texto)

    # ---------- vista ----------
    def _mostrar(self, fila):
        if not (0 <= fila < len(self.filas)):
            return
        f = self.filas[fila]
        self.b_pareja.setEnabled(f["antes"] is not None)
        for img, ruta, cual in ((self.img_antes, f["antes"], "antes"), (self.img_despues, f["despues"], "despues")):
            if ruta is None:
                img.quitar("Sin pareja")
            else:
                img.quitar("Cargando…")
                self.cargador.pedir((cual, fila), ruta, 1600)
        e = self.estados.get(str(f["antes"])) if f["tipo"] == "par" else None
        if f["tipo"] == "sin_pareja":
            self.estado_par.setText(f'<span style="color:{ROJO}">Sin pareja con el mismo nombre</span>')
        elif e is None:
            self.estado_par.setText(f'<span style="color:{GRIS}">Preparando…</span>')
        elif e["estado"] == "ok":
            self.estado_par.setText(f'<span style="color:{VERDE}">✓ Alineación correcta</span>')
        elif e["estado"] == "corregido":
            self.estado_par.setText(f'<span style="color:{AZUL}">✓ {e["detalle"].capitalize()}</span>')
        else:
            self.estado_par.setText(f'<span style="color:{NARANJA}">Apartado del entrenamiento: {e["detalle"]}. '
                                    f'Si la pareja es otra foto, elígela.</span>')

    def _foto_lista(self, clave, img, tam):
        tipo, i = clave
        if tipo == "mini":
            if 0 <= i < len(self.filas) and not img.isNull():
                self.filas[i]["item"].setIcon(QIcon(QPixmap.fromImage(img)))
            return
        if i != self.tira.currentRow() or not (0 <= i < len(self.filas)):
            return
        f = self.filas[i]
        medidas = f"{tam[0]}×{tam[1]}" if tam and tam[0] else "no se pudo leer"
        img_w, pie, ruta, txt = ((self.img_antes, self.pie_antes, f["antes"], "Antes") if tipo == "antes" else
                                 (self.img_despues, self.pie_despues, f["despues"], "Después"))
        img_w.poner(img) if not img.isNull() else img_w.quitar("No se pudo abrir esta foto")
        pie.setText(f"{txt} · {ruta.name} · {medidas}")

    def primera_foto(self):
        return self.pares[0][1] if self.pares else None

    def detener(self):
        if self.trabajo:
            self.trabajo.cancelar()
            self.trabajo.wait(5000)
