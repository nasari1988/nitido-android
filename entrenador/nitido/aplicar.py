"""Aplicar el modelo a una foto completa: se reduce y rellena como al entrenar, el modelo da la
corrección y esa corrección se agranda y se suma a la foto original (tono y color); en transformación, donde
cambia se reemplaza (sin la textura vieja debajo); en 🌀 deformación el movimiento se aplica a la foto grande.
Si el modelo se entrenó recortado a la figura, aquí se recorta igual (con MediaPipe si se entrenó con él, o
por fondo liso) y la corrección se pega solo en esa zona, con la orilla difuminada. Si se entrenó delimitado a
la silueta, la corrección solo actúa dentro de la persona; el resto de la foto queda idéntico."""
import cv2
import numpy as np

from .preparar import MARGEN_FIGURA, entrada_modelo, figura

_detector = {"det": None, "probado": False}


def detector():
    """El detector de personas, abierto una sola vez y reusado (o None si no se puede)."""
    if not _detector["probado"]:
        from . import persona
        _detector["probado"] = True
        _detector["det"] = persona.abrir(lambda texto: print(texto, flush=True))
    return _detector["det"]


def _salida_modelo(net, rgb, lado, dispositivo, pers=None):
    """Corre el modelo en la zona: devuelve (salida, límite o None, colocación).
    En el plan «forma y luego color», `salida` es (flujo, corrección de color)."""
    import torch

    from . import modelo as M
    x, (ar, iz, h, w) = entrada_modelo(rgb, lado)
    with torch.no_grad():
        t = torch.from_numpy(x)[None].to(dispositivo)
        lim = None
        if getattr(net, "limite_silueta", False):
            p = torch.full((1, 1, lado, lado), -1.0, device=t.device)  # −1: «no sé», usar fondo liso
            if pers is not None:
                p.zero_()
                chica = cv2.resize(pers.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
                p[0, 0, ar:ar + h, iz:iz + w] = torch.from_numpy(chica).to(t.device)
            lim = M.limite_silueta(t[:, :3].float(), p, getattr(net, "margen_silueta", M.MARGEN_SILUETA))
        if isinstance(net, M.Cascada):
            flujo, _ = net.forma.separar(net.forma(t).float())
            if lim is not None:
                flujo = flujo * lim
            estirada = M.deformar(t[:, :3].float(), flujo).clamp(0, 1)
            c = net.color(torch.cat([estirada, t[:, 3:4].float()], 1)).float()
            salida = (flujo, c if lim is None else c * lim)
        else:
            salida = net(t).float()
    return salida, lim, (ar, iz, h, w)


def _recorte(arr, col):
    ar, iz, h, w = col
    return arr[0].cpu().numpy().transpose(1, 2, 0)[ar:ar + h, iz:iz + w]


def correccion(net, rgb, lado, dispositivo, pers=None):
    """Corrección (lo que hay que sumar) a la resolución del modelo, sin el relleno."""
    salida, lim, col = _salida_modelo(net, rgb, lado, dispositivo, pers)
    return _recorte(salida if lim is None else salida * lim, col)


def _mover(base, flujo, col, lado):
    """Aplica el movimiento (calculado chico) a la foto grande: la piel y la tela quedan nítidas."""
    zh, zw = base.shape[:2]
    _, _, h, w = col
    escala = lado / 2 * zw / w  # 1.0 de flujo = media imagen del modelo → píxeles de la zona
    dx = cv2.resize(flujo[..., 0], (zw, zh), interpolation=cv2.INTER_LINEAR) * escala
    dy = cv2.resize(flujo[..., 1], (zw, zh), interpolation=cv2.INTER_LINEAR) * escala
    gx, gy = np.meshgrid(np.arange(zw, dtype=np.float32), np.arange(zh, dtype=np.float32))
    return cv2.remap(base, gx + dx, gy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _reemplazar(base, c, col):
    """Donde la corrección cambia algo se REEMPLAZA (sin la textura vieja debajo); donde no, se suma."""
    zh, zw = base.shape[:2]
    _, _, h, w = col
    c_grande = cv2.resize(c, (zw, zh), interpolation=cv2.INTER_LINEAR)
    suave = cv2.resize(cv2.resize(base, (w, h), interpolation=cv2.INTER_AREA), (zw, zh), interpolation=cv2.INTER_LINEAR)
    peso = np.clip((np.abs(c_grande).max(2, keepdims=True) - 0.04) / 0.08, 0, 1)
    return base + c_grande - peso * (base - suave)


def _zona_editada(net, zona, lado, dispositivo, pers):
    """La zona ya editada, a su resolución completa (float 0–1)."""
    from . import modelo as M
    salida, lim, col = _salida_modelo(net, zona, lado, dispositivo, pers)
    zh, zw = zona.shape[:2]
    base = zona.astype(np.float32) / 255
    if isinstance(net, M.Cascada):  # primero estirar la foto grande, luego pintar el color encima
        flujo, c = salida
        return _reemplazar(_mover(base, _recorte(flujo, col), col, lado), _recorte(c, col), col)
    if isinstance(net, M.Deformacion):
        flujo, color = net.separar(salida)
        if lim is not None:
            flujo, color = flujo * lim, color * lim
        movida = _mover(base, _recorte(flujo, col), col, lado)
        return movida + cv2.resize(_recorte(color, col), (zw, zh), interpolation=cv2.INTER_LINEAR)
    c = _recorte(salida if lim is None else salida * lim, col)
    if isinstance(net, M.MiEdicion):
        return base + cv2.resize(c, (zw, zh), interpolation=cv2.INTER_LINEAR)  # tono y color: sumar
    return _reemplazar(base, c, col)  # transformación


def _difuminado(h, w, ancho):
    """1 adentro, baja a 0 en las orillas de la caja (para que no se note el recorte)."""
    ys = np.minimum(np.arange(h), np.arange(h)[::-1])[:, None]
    xs = np.minimum(np.arange(w), np.arange(w)[::-1])[None, :]
    return np.clip(np.minimum(ys, xs) / max(1, ancho), 0, 1).astype(np.float32)[..., None]


def aplicar(net, rgb, lado, dispositivo="cpu", fuerza=1.0):
    """rgb uint8 H×W×3 → resultado uint8 del mismo tamaño."""
    pers = None
    if getattr(net, "persona", False):
        det = detector()
        if det is None:
            raise RuntimeError("este modelo se entrenó con el detector de personas y no se pudo abrir "
                               "(revisa el registro)")
        pers = det.persona(rgb)
    caja = None
    if getattr(net, "figura", False):
        if pers is not None:
            from . import persona
            caja = persona.caja(pers, MARGEN_FIGURA)
        else:
            caja = figura(rgb)
    x0, y0, x1, y1 = caja or (0, 0, rgb.shape[1], rgb.shape[0])
    zona = rgb[y0:y1, x0:x1]
    editada = _zona_editada(net, zona, lado, dispositivo, None if pers is None else pers[y0:y1, x0:x1])
    cambio = editada - zona.astype(np.float32) / 255
    if caja:
        cambio = cambio * _difuminado(zona.shape[0], zona.shape[1], 0.02 * max(zona.shape[:2]))
    out = rgb.astype(np.float32) / 255
    out[y0:y1, x0:x1] += fuerza * cambio
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
