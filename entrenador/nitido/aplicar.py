"""Aplicar el modelo a una foto completa: se reduce y rellena como al entrenar, el modelo da la
corrección y esa corrección se agranda y se suma a la foto original (nada pierde nitidez).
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


def correccion(net, rgb, lado, dispositivo, pers=None):
    import torch

    from . import modelo as M
    x, (ar, iz, h, w) = entrada_modelo(rgb, lado)
    with torch.no_grad():
        t = torch.from_numpy(x)[None].to(dispositivo)
        c = net(t).float()
        if getattr(net, "limite_silueta", False):
            p = torch.full((1, 1, lado, lado), -1.0, device=t.device)  # −1: «no sé», usar fondo liso
            if pers is not None:
                p.zero_()
                chica = cv2.resize(pers.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
                p[0, 0, ar:ar + h, iz:iz + w] = torch.from_numpy(chica).to(t.device)
            c = c * M.limite_silueta(t[:, :3].float(), p, getattr(net, "margen_silueta", M.MARGEN_SILUETA))
        c = c[0].cpu().numpy().transpose(1, 2, 0)
    return c[ar:ar + h, iz:iz + w]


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
    c = correccion(net, zona, lado, dispositivo, None if pers is None else pers[y0:y1, x0:x1])
    c = cv2.resize(c, (zona.shape[1], zona.shape[0]), interpolation=cv2.INTER_LINEAR)
    if caja:
        c = c * _difuminado(zona.shape[0], zona.shape[1], 0.02 * max(zona.shape[:2]))
    out = rgb.astype(np.float32) / 255
    out[y0:y1, x0:x1] += fuerza * c
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
