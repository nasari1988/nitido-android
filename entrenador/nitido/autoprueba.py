"""Autoprueba: revisa la app de punta a punta con datos inventados (nunca con tus fotos) y deja un
reporte en registros/autoprueba-*.txt para que me lo mandes. Sin Qt: se puede correr desde la ventana
(Herramientas › Autoprueba) o desde la terminal (python3 nitido_entrenador.py --autoprueba)."""
import json
import multiprocessing as mp
import os
import platform
import queue
import shutil
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION, instalar, rutas, sistema

ICONO = {"ok": "✓", "aviso": "!", "falla": "✕", "omitido": "–"}


class Prueba:
    def __init__(self, avisar):
        self.avisar = avisar
        self.resultados = []

    def registrar(self, nombre, estado, detalle, t0):
        r = {"nombre": nombre, "estado": estado, "detalle": detalle, "segundos": round(time.time() - t0, 1)}
        self.resultados.append(r)
        self.avisar("resultado", r)

    def paso(self, nombre, func):
        self.avisar("inicio", {"nombre": nombre})
        t0 = time.time()
        try:
            estado, detalle = func()
        except Exception as e:  # noqa: BLE001
            estado, detalle = "falla", f"{e.__class__.__name__}: {e}\n{traceback.format_exc(limit=4)}"
        self.registrar(nombre, estado, detalle, t0)
        return estado


def correr(avisar=lambda tipo, datos: None, con_sdk=True, vueltas=120):
    """Corre todas las pruebas. Devuelve (resultados, ruta del reporte .txt)."""
    pr = Prueba(avisar)
    tmp = Path(tempfile.mkdtemp(prefix="nitido-autoprueba-"))
    proy = tmp / "proyecto"
    datos = {}

    def log(t):
        avisar("log", {"texto": t})

    # las fotos inventadas no tienen personas reales: ahí se usa el método de fondo liso; el detector
    # de MediaPipe se prueba aparte en su propio paso
    os.environ["NITIDO_SIN_PERSONA"] = "1"

    # 1 · entorno
    def entorno():
        m = instalar.leer_marca() or {}
        import torch
        d = f"Python {platform.python_version()} · PyTorch {torch.__version__} (CUDA {torch.version.cuda}) · " \
            f"índice {m.get('indice')} · {sistema.os_release()['nombre']}"
        if not instalar.marca_vigente():
            return "aviso", d + " · el entorno no coincide con requisitos.txt: corre bash instalar.sh"
        return "ok", d
    pr.paso("Entorno", entorno)

    # 2 · tarjeta
    def gpu():
        g = instalar.probar_gpu()
        datos["gpu"] = g
        nv = sistema.nvidia()
        modo = sistema.modo_graficos()
        if g.get("disponible") and g.get("prueba"):
            return "ok", f"{g['nombre']} · {g['capacidad']} · {g['vram_gb']} GB · driver {nv.get('driver')} · " \
                         f"modo {modo}"
        return "aviso", "PyTorch no ve la tarjeta (se entrena con el procesador): " + \
            (g.get("error") or "") + " · " + " ".join(sistema.consejos_gpu(nv, modo, torch_ve=False))
    pr.paso("Tarjeta NVIDIA", gpu)

    # 3 · sensores
    def sensores():
        from .sensores import Sensores
        s = Sensores()
        time.sleep(0.5)
        d = s.leer()
        s.cerrar()
        faltan = [n for k, n in (("cpu_c", "temp. CPU"), ("ram_c", "temp. RAM"), ("gpu_pct", "uso GPU"),
                                 ("gpu_c", "temp. GPU"), ("vram_total_gb", "VRAM")) if d.get(k) is None]
        txt = ", ".join(f"{k}={v:.1f}" if isinstance(v, float) else f"{k}={v}" for k, v in d.items())
        if s.error_nvml:
            txt += f" · NVML: {s.error_nvml}"
        sin_gpu = not (datos.get("gpu") or {}).get("disponible")
        grave = [f for f in faltan if f != "temp. RAM" and not (sin_gpu and f in ("uso GPU", "temp. GPU", "VRAM"))]
        return ("aviso" if grave else "ok"), txt + (f" · sin sensor: {', '.join(faltan)}" if faltan else "")
    pr.paso("Monitor (sensores)", sensores)

    # 4 · datos inventados y preparación
    def preparar():
        from . import parejas as PJ, preparar as P, sintetico
        esp = sintetico.crear(tmp / "datos")
        d = tmp / "datos" / "despues"
        (d / "foto_07.jpg").rename(d / "foto_07-Editar.jpg")   # como lo exporta un editor
        (d / "foto_09.jpg").rename(d / "exportada_4821.jpg")   # nombre que no se parece en nada
        pares_d, sa, sd = PJ.emparejar(tmp / "datos" / "antes", d, 85, cache=PJ.Cache(tmp / "huellas.json"))
        pares = [(x["nombre"], x["antes"], x["despues"]) for x in pares_d]
        como = {x["nombre"]: x for x in pares_d}
        idx = P.preparar_todo(proy, [(n, str(a), str(d)) for n, a, d in pares], 256)
        por = {e["nombre"]: e for e in idx["pares"]}
        problemas = []
        if len(pares) != 12 or [p.name for p in sa + sd] != [esp["sin_pareja"]]:
            problemas.append(f"emparejado: {len(pares)} pares, sin pareja {[p.name for p in sa + sd]}")
        if como.get("foto_07.jpg", {}).get("despues", Path()).name != "foto_07-Editar.jpg":
            problemas.append("no emparejó foto_07 con foto_07-Editar")
        if como.get("foto_09.jpg", {}).get("despues", Path()).name != "exportada_4821.jpg":
            problemas.append("no emparejó foto_09 por contenido")
        datos["sim"] = como.get("foto_09.jpg", {}).get("similitud")
        m = por[esp["movida"]]
        if m["estado"] != "corregido":
            problemas.append(f"la foto movida quedó «{m['estado']}»: {m['detalle']}")
        else:
            datos["mov"] = m["detalle"]
        if por[esp["otro_tamano"]]["estado"] == "apartado":
            problemas.append("la de otro tamaño quedó apartada")
        apartados = [e["nombre"] for e in idx["pares"] if e["estado"] == "apartado"]
        if apartados:
            problemas.append(f"apartados: {apartados}")
        estados = {k: sum(1 for e in idx["pares"] if e["estado"] == k) for k in ("ok", "corregido", "apartado")}
        txt = f"{len(pares)} pares, 1 sin pareja · {estados} · movida: {m['detalle']} (se movió 9,8 px y 0,6°) · " \
              f"«-Editar» por nombre parecido · nombre distinto por contenido ({datos.get('sim')} %)"
        return ("falla" if problemas else "ok"), txt + ("" if not problemas else " · " + " · ".join(problemas))
    if pr.paso("Preparación automática (emparejar por nombre y contenido, alinear, rellenar)", preparar) == "falla":
        return _terminar(pr, tmp, avisar)

    # 5 · entrenamiento en proceso aparte, con memoria llena simulada y pausa/reanudar
    def entrenar():
        from . import entrenar as E
        ctx = mp.get_context("spawn")
        q, o = ctx.Queue(), ctx.Queue()
        usar_cpu = not (datos.get("gpu") or {}).get("disponible")
        os.environ["NITIDO_FORZAR_OOM"] = "1"
        os.environ["NITIDO_FORZAR_NAN"] = "1"
        p = ctx.Process(target=E.proceso, args=(str(proy), {"lado": 256, "vueltas": vueltas, "lote": 4, "base": 16,
                                                             "usar_cpu": usar_cpu}, q, o))
        p.start()
        os.environ.pop("NITIDO_FORZAR_OOM", None)
        os.environ.pop("NITIDO_FORZAR_NAN", None)
        vio_oom = pausado = reanudado = vio_fp32 = False
        fin, hist, t0 = None, [], time.time()
        while True:
            try:
                m = q.get(timeout=900)
            except queue.Empty:
                p.terminate()
                return "falla", "el entrenamiento no respondió en 15 minutos"
            if m["tipo"] == "lote":
                vio_oom = True
            elif m["tipo"] == "log":
                log("  " + m["texto"])
                vio_fp32 = vio_fp32 or "precisión completa" in m["texto"]
            elif m["tipo"] == "vuelta":
                hist = m["historial"]
                if m["vuelta"] == 2 and not pausado:
                    o.put("pausar")
            elif m["tipo"] == "estado" and m["estado"] == "pausado":
                pausado = True
                o.put("reanudar")
            elif m["tipo"] == "estado" and m["estado"] == "entrenando" and pausado:
                reanudado = True
            elif m["tipo"] in ("fin", "error"):
                fin = m
                break
        p.join(30)
        if fin["tipo"] == "error":
            return "falla", fin["texto"] + "\n" + fin.get("detalle", "")
        mejor = max(hist) if hist else float("nan")
        datos["seg_vuelta"] = (time.time() - t0) / max(1, len(hist))
        problemas = [t for c, t in ((vio_oom, "no bajó el lote ante memoria llena"), (pausado, "no pausó"),
                                    (reanudado, "no reanudó"),
                                    ((proy / "modelo" / "mejor.pt").exists(), "no guardó mejor.pt"),
                                    (len(hist) == vueltas, f"hizo {len(hist)} de {vueltas} vueltas"),
                                    (vio_fp32 or usar_cpu, "no pasó a FP32 ante valores inválidos")) if not c]
        txt = f"{'procesador' if usar_cpu else 'tarjeta'} · {len(hist)} vueltas · parecido: " + \
              " → ".join(f"{v:.0f} %" for v in hist[:: max(1, len(hist) // 6)]) + f" · mejor {mejor:.1f} % · " \
              f"{datos['seg_vuelta']:.1f} s por vuelta (10 pares, 256×256)"
        if problemas:
            return "falla", txt + " · " + ", ".join(problemas)
        return ("ok" if mejor >= 30 else "aviso"), txt + ("" if mejor >= 30 else " · aprendió poco")
    if pr.paso("Entrenamiento (proceso aparte, lote automático, pausa y reanudar)", entrenar) == "falla":
        return _terminar(pr, tmp, avisar)

    # 5b · transformación (pix2pix) con el dataset inventado de cambio de ropa
    def transformacion():
        from . import entrenar as E, parejas as PJ, preparar as P, sintetico
        datos_r = tmp / "ropa"
        sintetico.crear(datos_r, n=16, tipo="ropa", semilla=11)
        pares_r, _, _ = PJ.emparejar(datos_r / "antes", datos_r / "despues", 85)
        proy_r = tmp / "proyecto_ropa"
        P.preparar_todo(proy_r, [(x["nombre"], str(x["antes"]), str(x["despues"])) for x in pares_r], 256)
        usar_cpu = not (datos.get("gpu") or {}).get("disponible")
        n_vueltas = 25 if usar_cpu else 80
        ctx = mp.get_context("spawn")
        q, o = ctx.Queue(), ctx.Queue()
        p = ctx.Process(target=E.proceso, args=(str(proy_r), {"tipo": "transformacion", "lado": 256, "vueltas": n_vueltas,
                                                               "lote": 4, "base": 16, "usar_cpu": usar_cpu}, q, o))
        p.start()
        hist, fin, t0 = [], None, time.time()
        while True:
            try:
                m = q.get(timeout=1800)
            except queue.Empty:
                p.terminate()
                return "falla", "el entrenamiento de transformación no respondió en 30 minutos"
            if m["tipo"] == "log":
                log("  " + m["texto"])
            elif m["tipo"] == "vuelta":
                hist = m["historial"]
            elif m["tipo"] in ("fin", "error"):
                fin = m
                break
        p.join(30)
        if fin["tipo"] == "error":
            return "falla", fin["texto"] + "\n" + fin.get("detalle", "")
        mejor = max(hist) if hist else float("nan")
        txt = f"{'procesador' if usar_cpu else 'tarjeta'} · vestido rojo → ropa deportiva con franjas · {len(hist)} " \
              f"vueltas · parecido: " + " → ".join(f"{v:.0f} %" for v in hist[:: max(1, len(hist) // 6)]) + \
              f" · mejor {mejor:.1f} % · {(time.time() - t0) / max(1, len(hist)):.1f} s por vuelta (13 pares, 256×256)"
        # recorte a la figura (fondo liso de catálogo): debe encontrar la figura; con fondo con textura, no recortar
        import cv2
        import numpy as np
        liso = np.full((900, 600, 3), 236, np.uint8)
        cv2.ellipse(liso, (300, 500), (90, 280), 0, 0, 360, (180, 40, 50), -1)
        cv2.circle(liso, (300, 180), 60, (200, 160, 140), -1)
        caja = P.figura(liso)
        textura = (np.random.default_rng(1).random((900, 600, 3)) * 255).astype(np.uint8)
        fig_ok = caja is not None and caja[0] < 210 and caja[2] > 390 and caja[1] < 120 and P.figura(textura) is None
        txt += " · recorte a la figura: " + ("ok" if fig_ok else f"falló ({caja})")
        bien = mejor >= 25 and fig_ok
        return ("ok" if bien else "aviso"), txt + ("" if mejor >= 25 else " · aprendió poco")
    pr.paso("Entrenamiento de transformación (cambio de ropa, con juez)", transformacion)

    # 6 · aplicar a una foto nueva
    def aplicar():
        import numpy as np

        from . import aplicar as A, modelo as M, sintetico
        import torch
        disp = "cuda" if (datos.get("gpu") or {}).get("disponible") else "cpu"
        net, _ = M.cargar(proy / "modelo" / "mejor.pt", disp)
        antes, objetivo, persona = sintetico.foto_de_prueba()
        with torch.no_grad():
            out = A.aplicar(net, antes, 256, disp)
        f = lambda z: z.astype(np.float32) / 255  # noqa: E731
        fondo = persona < 0.05
        cambio_fondo = float(np.abs(f(out) - f(antes))[fondo].mean())
        err_antes = float(np.abs(f(antes) - f(objetivo))[persona > 0.95].mean())
        err_modelo = float(np.abs(f(out) - f(objetivo))[persona > 0.95].mean())
        aprendido = 100 * (1 - err_modelo / err_antes)
        txt = f"foto 1200×800 nunca vista · persona: {aprendido:.0f} % de la edición · fondo cambió " \
              f"{cambio_fondo * 255:.1f}/255 en promedio"
        return ("ok" if aprendido > 25 and cambio_fondo < 0.02 else "aviso"), txt
    pr.paso("Aplicar a una foto nueva (resolución completa)", aplicar)

    # 7 · conversión
    def convertir():
        from . import convertir as C
        from .convertir import sdk
        pasos = {}
        r = C.convertir(proy, lambda t: log("  " + t), lambda k, e, t="": pasos.__setitem__(k, (e, t)),
                        sin_sdk_ok=True)
        txt = " · ".join(f"{k}: {e}{(' (' + t + ')') if t else ''}" for k, (e, t) in pasos.items())
        if r is None:
            if con_sdk and not sdk.estado()["listo"]:
                return "aviso", txt + " · SDK de Qualcomm no instalado: instálalo en el paso 5 y repite la " \
                                      "autoprueba para probar la compilación"
            return "ok", txt
        js = json.loads((Path(r) / "mi_edicion_ctx.onnx.json").read_text())
        faltan = [k for k in ("graph", "inputs", "outputs", "quant", "info") if k not in js]
        return ("falla" if faltan else "ok"), txt + f" · archivos en {r}" + (f" · faltan claves {faltan}" if faltan else "")
    pr.paso("Conversión para la NPU (ONNX, cuantización, comparación, QAIRT)", convertir)

    # 8 · Wi-Fi
    def wifi():
        import hashlib

        from . import enviar
        archivos = sorted((proy / "npu").rglob("*.onnx"))[:3]
        s = enviar.Servidor(archivos, "autoprueba", lambda t: log("  " + t), ip="127.0.0.1")
        try:
            m = json.load(urllib.request.urlopen(s.url, timeout=10))
            ok = all(hashlib.sha256(urllib.request.urlopen(a["url"], timeout=30).read()).hexdigest() == a["sha256"]
                     for a in m["archivos"])
            try:
                urllib.request.urlopen(s.url, timeout=10)
                unico = False
            except urllib.error.HTTPError as e:
                unico = e.code == 410
            real = enviar.ip_local()
        finally:
            s.detener()
        problemas = [t for c, t in ((ok, "huella sha256 distinta"), (unico, "la clave sirvió dos veces")) if not c]
        return ("falla" if problemas else "ok"), f"{len(m['archivos'])} archivos bajados y verificados · clave de un " \
                                                 f"solo uso · IP en tu red: {real}" + \
            (" · " + ", ".join(problemas) if problemas else "")
    pr.paso("Envío por Wi-Fi (servidor, QR, clave de un solo uso)", wifi)

    # 9 · detector de personas (MediaPipe)
    def detector():
        import time

        import numpy as np

        from . import persona
        with persona.Detector(lambda t: log("  " + t)) as det:
            foto = np.full((900, 600, 3), 200, np.uint8)
            t0 = time.time()
            for _ in range(3):
                mascara = det.persona(foto)
            ms = (time.time() - t0) / 3 * 1000
        ok = mascara.shape == (900, 600) and np.isfinite(mascara).all()
        return ("ok" if ok else "falla"), f"{persona.NOMBRE} {persona.VERSION} · huella {persona.huella_fijada()[:16]}… · " \
                                         f"{ms:.0f} ms por foto · proceso aparte, sin red ni claves"
    pr.paso("Detector de personas (MediaPipe, recorte y silueta con cualquier fondo)", detector)

    # 10 · modelo existente (ResNet-34 autorizada): bajar, verificar huella, leer aislado, copiar, fundir
    def existente():
        import torch

        from . import modelo as M
        from . import terceros
        net = M.ResNetUNet(32)
        n = net.cargar_existente(terceros.pesos(lambda t: log("  " + t)))
        net.eval()
        x = torch.rand(1, 4, 256, 256)
        with torch.no_grad():
            dif = float((net(x) - net.para_exportar()(x)).abs().max())
            inicio = float(net(x).abs().max())
        ok = n > 100 and dif < 1e-4 and inicio < 0.05
        return ("ok" if ok else "falla"), f"{terceros.NOMBRE} · commit {terceros.COMMIT[:7]} · huella " \
                                         f"{terceros.SHA256[:16]}… · {n} capas copiadas · {M.parametros(net) / 1e6:.1f} M " \
                                         f"parámetros · al fundir para la NPU cambia {dif:.1e} · empieza casi como copia " \
                                         f"({inicio:.3f})"
    pr.paso("Modelo existente (ResNet-34 autorizada: huella, lectura aislada, fundido para la NPU)", existente)

    # 9 · cuánto aguanta la tarjeta al tamaño real
    def rendimiento():
        import torch

        from . import modelo as M
        if not (datos.get("gpu") or {}).get("disponible"):
            return "omitido", "sin tarjeta"
        net = M.MiEdicion(24).cuda()
        opt = torch.optim.Adam(net.parameters())
        res, medidas = [], {}
        for lado in (512, 768, 1024):
            for lote in (4, 2, 1):
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats()
                try:
                    x = torch.rand(lote, 4, lado, lado, device="cuda")
                    t0 = time.time()
                    for _ in range(3):
                        with torch.autocast("cuda", dtype=torch.float16):
                            y = net(x).float().mean()
                        opt.zero_grad()
                        y.backward()
                        opt.step()
                    torch.cuda.synchronize()
                    s = (time.time() - t0) / 3 / lote
                    res.append(f"{lado}: lote {lote} cabe ({torch.cuda.max_memory_allocated() / 1e9:.1f} GB, "
                               f"{s:.2f} s por ejemplo)")
                    medidas[str(lado)] = {"lote": lote, "s_ejemplo": round(s, 3)}
                    break
                except torch.cuda.OutOfMemoryError:
                    del x
                    continue
            else:
                res.append(f"{lado}: no cabe ni con lote 1")
        # transformación: el pix2pix de tu proyecto anterior (64) y el que parte del modelo existente
        # (ResNet-34, aquí con pesos al azar: solo se mide tiempo y memoria), cada uno con su juez
        del net, opt
        for clave, nombre_m, hacer in (("pix2pix", "transformación", lambda: M.Pix2Pix(64)),
                                       ("resnet34", "modelo existente", lambda: M.ResNetUNet(32))):
            from . import entrenar as E
            aj_t = {"peso_juez": 0.01, "peso_rasgos": 0.1}
            g, j = hacer().cuda().train(), M.JuezDoble().cuda()
            og, oj = torch.optim.Adam(g.parameters()), torch.optim.Adam(j.parameters())
            for lado in (512, 768):
                for lote in (2, 1):
                    torch.cuda.empty_cache()
                    torch.cuda.reset_peak_memory_stats()
                    try:
                        x = torch.rand(lote, 4, lado, lado, device="cuda")
                        y = torch.rand(lote, 3, lado, lado, device="cuda")
                        t0 = time.time()
                        for _ in range(3):  # en FP32, como el entrenamiento real de transformación
                            if True:
                                pred = x[:, :3] + g(x).float()
                                lg = (pred - y).abs().mean() + E.perdida_juez_generador(j, x, pred, y, aj_t)
                            og.zero_grad()
                            lg.backward()
                            og.step()
                            if True:
                                lj = E.perdida_juez(j, x, y, pred.detach())
                            oj.zero_grad()
                            lj.backward()
                            oj.step()
                        torch.cuda.synchronize()
                        s = (time.time() - t0) / 3 / lote
                        res.append(f"{nombre_m} {lado}: lote {lote} cabe "
                                   f"({torch.cuda.max_memory_allocated() / 1e9:.1f} GB, {s:.2f} s por ejemplo)")
                        medidas[f"{clave}:{lado}"] = {"lote": lote, "s_ejemplo": round(s, 3)}
                        break
                    except torch.cuda.OutOfMemoryError:
                        continue
                else:
                    res.append(f"{nombre_m} {lado}: no cabe ni con lote 1")
            del g, j, og, oj
            instalar.soltar_memoria_tarjeta()
        instalar.soltar_memoria_tarjeta()
        cfg = rutas.leer_config()
        cfg["rendimiento"] = medidas  # para estimar cuánto tarda un entrenamiento antes de iniciarlo
        rutas.guardar_config(cfg)
        return "ok", " · ".join(res)
    pr.paso("Rendimiento de la tarjeta (tono y color, y transformación)", rendimiento)

    return _terminar(pr, tmp, avisar)


def _terminar(pr, tmp, avisar):
    os.environ.pop("NITIDO_SIN_PERSONA", None)  # tus proyectos sí usan el detector
    instalar.soltar_memoria_tarjeta()
    rutas.REGISTROS.mkdir(parents=True, exist_ok=True)
    fecha = time.strftime("%Y%m%d-%H%M%S")
    nv = sistema.nvidia()
    cab = [f"NÍTIDO ENTRENADOR · AUTOPRUEBA {fecha} · app {VERSION}",
           f"{sistema.os_release()['nombre']} · Python {platform.python_version()} · "
           f"GPU {nv.get('nombre', '—')} · driver {nv.get('driver', '—')} · CUDA {nv.get('cuda_max', '—')} · "
           f"modo de gráficos {sistema.modo_graficos()} · sesión {sistema.sesion() or '?'}", ""]
    lineas = [f"{ICONO[r['estado']]} {r['nombre']} ({r['segundos']} s)\n    {r['detalle']}" for r in pr.resultados]
    resumen = {k: sum(1 for r in pr.resultados if r["estado"] == k) for k in ICONO}
    pie = ["", f"Resumen: {resumen['ok']} bien, {resumen['aviso']} avisos, {resumen['falla']} fallas, "
               f"{resumen['omitido']} omitidas"]
    texto = "\n".join(cab + lineas + pie)
    txt = rutas.REGISTROS / f"autoprueba-{fecha}.txt"
    txt.write_text(texto, encoding="utf-8")
    (rutas.REGISTROS / f"autoprueba-{fecha}.json").write_text(
        json.dumps({"resultados": pr.resultados, "resumen": resumen}, indent=1, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    avisar("fin", {"texto": texto, "archivo": str(txt), "resumen": resumen})
    return pr.resultados, txt
