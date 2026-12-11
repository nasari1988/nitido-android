"""Del modelo entrenado a los 3 archivos que baja el teléfono, igual que ci/npu_build.sh de Nítido:
exportar ONNX → calibrar y simular la cuantización → qairt-converter → qairt-quantizer (W8A16) →
qnn-context-binary-generator (v73, O3; si falla, O2) → EPContext → empaquetar con info.

Si algo falla o la comparación sale mal, se detiene y no queda nada para mandar."""
import io
import json
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .. import VERSION as VERSION_APP
from . import epctx, sdk
from .. import preparar
from ..modelo import MARGEN_SILUETA

NOMBRE = "mi_edicion"
OPS_NPU = {"Conv", "Relu", "Resize", "Concat", "Add", "GlobalAveragePool", "Constant",
           # el pix2pix de tu proyecto anterior: también los hace la NPU (HTP v73)
           "ConvTranspose", "InstanceNormalization", "LeakyRelu", "Tanh",
           # partir de un modelo existente (ResNet-34): normalizar la foto, MaxPool y la suma de los bloques
           "Sub", "Div", "Mul", "MaxPool"}
LIMITE_MEDIA = 0.006   # diferencia media de la corrección (escala 0–1) entre ONNX y la simulación cuantizada
LIMITE_P99 = 0.04      # el 99 % de los píxeles por debajo de esto
N_CALIBRACION = 32
PASOS = ["exportar", "cuantizar", "compilar", "comparar", "empaquetar"]


class Paro(RuntimeError):
    """La conversión se detuvo a propósito (el texto dice por qué)."""


def _entradas(carpeta_proyecto, solo_reservados=False, n=N_CALIBRACION):
    base = Path(carpeta_proyecto) / "preparados"
    indice = json.loads((base / "indice.json").read_text(encoding="utf-8"))
    pares = [e for e in indice["pares"] if e["estado"] != "apartado"]
    if solo_reservados:
        pares = [e for e in pares if e.get("reservado")] or pares[:1]
    sel = pares if len(pares) <= n else [pares[int(i)] for i in np.linspace(0, len(pares) - 1, n)]
    out = []
    for e in sel:
        a = np.asarray(Image.open(base / f"{e['clave']}_a.png"), np.float32) / 255
        m = np.asarray(Image.open(base / f"{e['clave']}_m.png"), np.float32)[..., None] / 255
        out.append(np.concatenate([a, m], 2).transpose(2, 0, 1)[None].copy())
    return out, indice["lado"]


def _quitar_identidades(m):
    """Quita los nodos Identity (quedan donde se fundieron las BatchNorm): no hacen nada y la NPU no los quiere."""
    g = m.graph
    salidas = {o.name for o in g.output}
    quitados = 0
    for n in [n for n in g.node if n.op_type == "Identity"]:
        ent, sal = n.input[0], n.output[0]
        if sal in salidas:
            continue
        for otro in g.node:
            for i, nombre in enumerate(otro.input):
                if nombre == sal:
                    otro.input[i] = ent
        g.node.remove(n)
        quitados += 1
    return quitados


def exportar(ruta_pt, destino, lado, parte=None):
    """Exporta el modelo (o, en el plan «forma y luego color», una de sus dos partes: "forma" o "color")."""
    import onnx
    import onnxruntime as ort
    import torch

    from .. import modelo as M
    net, datos = M.cargar(ruta_pt, "cpu")
    x = torch.rand(1, 4, lado, lado)
    todo = net
    if parte:
        net = getattr(todo, parte).eval()
    red = net.para_exportar() if hasattr(net, "para_exportar") else net  # BatchNorm fundidas
    torch.onnx.export(red, x, str(destino), opset_version=17, input_names=["entrada"], output_names=["salida"],
                      do_constant_folding=True, dynamo=False)
    m = onnx.load(str(destino))
    if _quitar_identidades(m):
        onnx.save(m, str(destino))
    onnx.checker.check_model(m)
    ops = {n.op_type for n in m.graph.node}
    raras = ops - OPS_NPU
    if raras:
        raise Paro(f"el modelo usa operaciones que la NPU no hace bien: {', '.join(sorted(raras))}")
    s = ort.InferenceSession(str(destino), providers=["CPUExecutionProvider"])
    with torch.no_grad():
        ref = net(x).numpy()
    dif = float(np.abs(s.run(None, {"entrada": x.numpy()})[0] - ref).max())
    if dif > 1e-3:
        raise Paro(f"el ONNX no da lo mismo que el modelo de PyTorch (diferencia {dif:.4f})")
    return {"ops": sorted(ops), "dif_pytorch": dif, "vuelta": datos.get("vuelta"), "parecido": datos.get("parecido"),
            "parametros": M.parametros(net), "figura": bool(getattr(todo, "figura", False)),
            "limite_silueta": bool(getattr(todo, "limite_silueta", False)),
            "margen_silueta": float(getattr(todo, "margen_silueta", MARGEN_SILUETA)),
            "persona": bool(getattr(todo, "persona", False)),
            "deformacion": ([float(q) for q in net.limites] if isinstance(net, M.Deformacion) else None),
            "cascada": isinstance(todo, M.Cascada), "parte": parte}


def es_cascada(ruta_pt):
    import torch
    return str(torch.load(ruta_pt, map_location="cpu", weights_only=True).get("arq", "")).startswith("cascada_")


def entradas_color(ruta_pt, entradas):
    """Lo que ve la red de color: la foto ya estirada por la parte de forma (+ la máscara)."""
    import torch

    from .. import modelo as M
    net, _ = M.cargar(ruta_pt, "cpu")
    net.eval()
    out = []
    with torch.no_grad():
        for x in entradas:
            t = torch.from_numpy(x)
            flujo, _ = net.forma.separar(net.forma(t).float())
            if getattr(net, "limite_silueta", False):
                flujo = flujo * M.limite_silueta(t[:, :3], None, getattr(net, "margen_silueta", MARGEN_SILUETA))
            est = M.deformar(t[:, :3], flujo).clamp(0, 1)
            out.append(torch.cat([est, t[:, 3:4]], 1).numpy().astype(np.float32))
    return out


def simular_cuantizado(onnx_path, sim_path, calib):
    """W8A16 por canal como en el teléfono, simulado en la PC con ONNX Runtime (formato QDQ)."""
    from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static

    class Lector(CalibrationDataReader):
        def __init__(self):
            self.it = iter(calib)

        def get_next(self):
            x = next(self.it, None)
            return None if x is None else {"entrada": x}

    quantize_static(str(onnx_path), str(sim_path), Lector(), quant_format=QuantFormat.QDQ,
                    activation_type=QuantType.QUInt16, weight_type=QuantType.QInt8, per_channel=True,
                    extra_options={"UseQDQContribOps": True, "ActivationSymmetric": False})


def _foto_de(x, y, limites):
    """La foto que resulta de la salida del modelo: foto + corrección, o 🌀 mover + color."""
    if y.shape[1] == 5 and limites:
        import torch

        from ..modelo import deformar
        flujo = torch.from_numpy(y[:, :2] * limites[0])
        color = torch.from_numpy(y[:, 2:5] * limites[1])
        return np.clip((deformar(torch.from_numpy(x[:, :3]), flujo) + color).numpy(), 0, 1)
    return np.clip(x[:, :3] + y, 0, 1)


def comparar(onnx_path, sim_path, muestras, carpeta_imgs, limites=None):
    """Corre el ONNX original y el cuantizado simulado; devuelve números y deja 3 imágenes para la ventana.
    Se compara la foto resultante (en 🌀 también el movimiento: un error en él se nota en la foto)."""
    import onnxruntime as ort
    a = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    b = ort.InferenceSession(str(sim_path), providers=["CPUExecutionProvider"])
    difs, imgs = [], None
    for x in muestras[:4]:
        ya = _foto_de(x, a.run(None, {"entrada": x})[0], limites)
        yb = _foto_de(x, b.run(None, {"entrada": x})[0], limites)
        msk = x[:, 3:4] > 0.5
        d = np.abs(ya - yb)[np.broadcast_to(msk, ya.shape)]
        difs.append(d)
        if imgs is None:
            ra, rb = ya[0], yb[0]
            dd = np.clip(np.abs(ra - rb) * 10, 0, 1)
            imgs = [ra, rb, dd]
    todo = np.concatenate(difs)
    res = {"media": float(todo.mean()), "p99": float(np.percentile(todo, 99)), "maxima": float(todo.max()),
           "limite_media": LIMITE_MEDIA, "limite_p99": LIMITE_P99}
    res["ok"] = res["media"] <= LIMITE_MEDIA and res["p99"] <= LIMITE_P99
    carpeta_imgs.mkdir(parents=True, exist_ok=True)
    for nombre, arr in zip(("onnx", "npu", "diferencia"), imgs):
        Image.fromarray((arr.transpose(1, 2, 0) * 255 + 0.5).astype(np.uint8)).save(carpeta_imgs / f"{nombre}.png")
    return res


def _htp_config(carpeta, opt, nombre=NOMBRE):
    cfg = carpeta / f"htp_config_{nombre}.json"
    cfg.write_text(json.dumps({
        "graphs": [{"graph_names": [nombre], "O": opt, "vtcm_mb": 0}],
        "devices": [{"dsp_arch": sdk.DSP_ARCH, "cores": [{"core_id": 0, "perf_profile": "burst",
                                                          "rpc_control_latency": 100}]}]}, indent=1))
    ext = carpeta / f"htp_ext_{nombre}.json"
    lib = sdk.raiz() / "lib" / "x86_64-linux-clang"
    ext.write_text(json.dumps({"backend_extensions": {"shared_library_path": str(lib / "libQnnHtpNetRunExtensions.so"),
                                                      "config_file_path": str(cfg)}}))
    return ext


def compilar(onnx_path, lista, trabajo, avisar, nombre=NOMBRE):
    r = sdk.raiz()
    binarios, lib, env = r / "bin" / "x86_64-linux-clang", r / "lib" / "x86_64-linux-clang", sdk.entorno()
    py = str(sdk.PY_SDK)
    f_dlc, q_dlc = trabajo / f"{nombre}_f.dlc", trabajo / f"{nombre}.dlc"
    sdk._correr([py, binarios / "qairt-converter", "--input_network", onnx_path, "--output_path", f_dlc], avisar,
                env=env, cwd=trabajo)
    sdk._correr([py, binarios / "qairt-quantizer", "--input_dlc", f_dlc, "--input_list", lista, "--output_dlc", q_dlc,
                 "--act_bitwidth", "16", "--weights_bitwidth", "8", "--bias_bitwidth", "32",
                 "--use_per_channel_quantization"], avisar, env=env, cwd=trabajo)
    salida = trabajo / "out"
    salida.mkdir(exist_ok=True)
    for opt in (3, 2):
        try:
            sdk._correr([binarios / "qnn-context-binary-generator", "--backend", lib / "libQnnHtp.so",
                         "--model", lib / "libQnnModelDlc.so", "--dlc_path", q_dlc, "--binary_file", nombre,
                         "--output_dir", salida, "--config_file", _htp_config(trabajo, opt, nombre)], avisar, env=env,
                        cwd=trabajo)
            break
        except RuntimeError:
            if opt == 2:
                raise
            avisar("reintento la compilación con optimización 2")
    ctx_json = trabajo / f"ctx_{nombre}.json"
    sdk._correr([binarios / "qnn-context-binary-utility", "--context_binary", salida / f"{nombre}.bin",
                 "--json_file", ctx_json], avisar, env=env, cwd=trabajo)
    return salida / f"{nombre}.bin", ctx_json


def convertir(carpeta_proyecto, avisar, paso=lambda clave, estado, texto="": None, sin_sdk_ok=False):
    """Corre todo. `paso(clave, 'trabajo'|'ok'|'error'|'omitido', texto)` informa a la ventana.
    Devuelve la carpeta con los 3 archivos (o None si sin_sdk_ok y no hay SDK: solo pruebas)."""
    carpeta = Path(carpeta_proyecto)
    pt = carpeta / "modelo" / "mejor.pt"
    if not pt.exists():
        raise Paro("todavía no hay un modelo entrenado (paso 3)")
    trabajo = carpeta / "npu" / "trabajo"
    shutil.rmtree(trabajo, ignore_errors=True)
    trabajo.mkdir(parents=True)
    t0 = time.time()

    calib, lado = _entradas(carpeta)
    muestras, _ = _entradas(carpeta, solo_reservados=True, n=4)
    # plan «forma y luego color»: dos modelos para la NPU (la app mueve la foto entre los dos)
    partes = [("forma", f"{NOMBRE}_forma"), ("color", f"{NOMBRE}_color")] if es_cascada(pt) else [(None, NOMBRE)]
    hechos = []
    for parte, nombre in partes:
        tag = f" ({parte})" if parte else ""
        c_parte, m_parte = (calib, muestras) if parte != "color" else (entradas_color(pt, calib), entradas_color(pt, muestras))
        paso("exportar", "trabajo")
        onnx_path = trabajo / f"{nombre}.onnx"
        exp = exportar(pt, onnx_path, lado, parte)
        paso("exportar", "ok", f"opset 17 · entrada fija 1×4×{lado}×{lado} · {exp['parametros']:,} parámetros{tag}"
             .replace(",", " "))

        paso("cuantizar", "trabajo")
        cdir = trabajo / f"calibracion_{nombre}"
        cdir.mkdir()
        lineas = []
        for i, x in enumerate(c_parte):
            f = cdir / f"{i:02d}.raw"
            x.astype(np.float32).tofile(f)
            lineas.append(f"entrada:={f}")
        lista = cdir / "lista.txt"
        lista.write_text("\n".join(lineas) + "\n")
        sim = trabajo / f"{nombre}_simulado.onnx"
        simular_cuantizado(onnx_path, sim, c_parte)
        paso("cuantizar", "ok", f"{len(c_parte)} fotos tuyas · activaciones 16 bits, pesos 8 por canal{tag}")

        paso("comparar", "trabajo")
        comp = comparar(onnx_path, sim, m_parte, carpeta / "npu" / ("comparacion" + (f"_{parte}" if parte else "")),
                        exp.get("deformacion"))
        texto = f"diferencia media {comp['media']:.4f} (límite {LIMITE_MEDIA}) · 99 % bajo {comp['p99']:.4f} " \
                f"(límite {LIMITE_P99}){tag}"
        if not comp["ok"]:
            paso("comparar", "error", texto)
            raise Paro("la versión cuantizada se aleja demasiado del original: " + texto)
        paso("comparar", "ok", texto)
        hechos.append({"parte": parte, "nombre": nombre, "onnx": onnx_path, "lista": lista, "exp": exp, "comp": comp})

    if not sdk.estado()["listo"]:
        if sin_sdk_ok:
            paso("compilar", "omitido", "SDK no instalado")
            paso("empaquetar", "omitido", "")
            return None
        raise Paro("falta instalar el SDK de Qualcomm (botón «Instalar SDK»)")
    for h in hechos:
        paso("compilar", "trabajo")
        h["binario"], h["ctx_json"] = compilar(h["onnx"], h["lista"], trabajo, avisar, h["nombre"])
        paso("compilar", "ok", f"QAIRT {sdk.VERSION} · {sdk.DSP_ARCH} · SoC {sdk.SOC_ID} · "
                               f"{h['binario'].stat().st_size / 1e6:.1f} MB" + (f" ({h['parte']})" if h["parte"] else ""))

    paso("empaquetar", "trabajo")
    destino = carpeta / "npu" / NOMBRE
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    archivos = []
    for h in hechos:
        archivos += _empaquetar(h, hechos, destino, carpeta, lado)
    faltan = [f.name for f in archivos if not f.exists()]
    if faltan:
        raise Paro("faltan archivos: " + ", ".join(faltan))
    paso("empaquetar", "ok", f"{len(archivos)} archivos en {destino} · {time.time() - t0:.0f} s")
    return destino


def _empaquetar(h, hechos, destino, carpeta, lado):
    nombre, exp, comp, binario, ctx_json = h["nombre"], h["exp"], h["comp"], h["binario"], h["ctx_json"]
    shutil.copy2(binario, destino / f"{nombre}.bin")
    macs = exp["parametros"] * lado * lado / 16  # estimación gruesa, solo para la nota de abajo
    info = {"version": time.strftime("%Y%m%d-%H%M%S"), "entrenador": VERSION_APP, "proyecto": carpeta.name,
            "vuelta": exp["vuelta"], "parecido": exp["parecido"], "lado": lado,
            "entrada": [1, 4, lado, lado], "salida": [1, 5 if exp.get("deformacion") else 3, lado, lado],
            "uso": "entrada = foto reducida y rellenada a cuadrado (repitiendo la orilla) + máscara (1 foto, 0 relleno); "
                   "salida = corrección: recortar la zona de la foto, agrandarla al tamaño original y sumarla",
            "recorte": ({"modo": "figura", "tol_fondo": preparar.TOL_FONDO, "margen": preparar.MARGEN_FIGURA,
                         "orilla": 0.02, "difuminado": 0.02,
                         "como": "ver nitido/preparar.py figura() y nitido/aplicar.py: si el fondo es liso, recortar a "
                                "la figura, aplicar ahí y pegar la corrección con la orilla difuminada"}
                        if exp["figura"] else {"modo": "foto completa"}),
            "silueta": ({"limitar": True, "margen": exp["margen_silueta"], "umbral": 0.08, "ancho": 0.02,
                         "como": "ver nitido/modelo.py limite_silueta(): multiplicar la corrección por la silueta "
                                "del antes agrandada; solo si el fondo es liso"}
                        if exp.get("limite_silueta") else {"limitar": False}),
            "persona": ({"modelo": "MediaPipe selfie_multiclass_256x256 float32/1", "persona": "1 - clase 0 (fondo)",
                         "entrada": "RGB 0-1, 256x256, la foto rellenada a cuadrado", "umbral": 0.5}
                        if exp.get("persona") else None),
            "salida_modelo": ({"tipo": "deformacion", "canales": 5, "max_desp": exp["deformacion"][0],
                        "max_color": exp["deformacion"][1],
                        "como": "canales 0-1 = movimiento x,y (×max_desp, 1.0 = media imagen del modelo), 2-4 = color "
                               "(×max_color, 0-1). Cada píxel toma el color de (posición + movimiento) en la foto "
                               "grande y se suma el color; ver nitido/aplicar.py _zona_editada()"}
                       if exp.get("deformacion") else {"tipo": "correccion", "canales": 3}),
            "sdk": sdk.VERSION, "dsp_arch": sdk.DSP_ARCH, "soc_id": sdk.SOC_ID, "comparacion": comp,
            "nota_npu": "modelo chico: medir en el teléfono si conviene CPU o NPU" if macs < 5e8 else "",
            "cascada": ({"orden": [x["nombre"] for x in hechos], "esta_parte": h["parte"],
                         "como": "1) correr la parte «forma» y mover la foto grande con su movimiento (como 🌀, sin "
                                "color); 2) reducir la foto ya movida igual que la entrada y correr la parte «color» "
                                "con ella + la máscara; 3) donde la corrección cambia algo, reemplazar en vez de sumar. "
                                "Ver nitido/aplicar.py _zona_editada()"} if exp.get("cascada") else None)}
    epctx.crear(ctx_json, destino / f"{nombre}_ctx.onnx", f"{nombre}.bin", sdk.VERSION, extra=info)
    return [destino / f"{nombre}.bin", destino / f"{nombre}_ctx.onnx", destino / f"{nombre}_ctx.onnx.json"]


def imagen_png(ruta):
    with open(ruta, "rb") as f:
        return io.BytesIO(f.read()).getvalue()
