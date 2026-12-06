"""Aplicar el modelo a una foto completa: se reduce y rellena como al entrenar, el modelo da la
corrección y esa corrección se agranda y se suma a la foto original (nada pierde nitidez).
Si el modelo se entrenó recortado a la figura (fondo liso), aquí se recorta igual y la corrección se pega solo
en esa zona, con la orilla difuminada; el resto de la foto queda idéntico."""
import cv2
import numpy as np

from .preparar import entrada_modelo, figura


def correccion(net, rgb, lado, dispositivo):
    import torch
    x, (ar, iz, h, w) = entrada_modelo(rgb, lado)
    from . import modelo as M
    with torch.no_grad():
        t = torch.from_numpy(x)[None].to(dispositivo)
        c = net(t).float()
        if getattr(net, "limite_silueta", False):
            c = c * M.limite_silueta(t[:, :3].float())
        c = c[0].cpu().numpy().transpose(1, 2, 0)
    return c[ar:ar + h, iz:iz + w]


def _difuminado(h, w, ancho):
    """1 adentro, baja a 0 en las orillas de la caja (para que no se note el recorte)."""
    ys = np.minimum(np.arange(h), np.arange(h)[::-1])[:, None]
    xs = np.minimum(np.arange(w), np.arange(w)[::-1])[None, :]
    return np.clip(np.minimum(ys, xs) / max(1, ancho), 0, 1).astype(np.float32)[..., None]


def aplicar(net, rgb, lado, dispositivo="cpu", fuerza=1.0):
    """rgb uint8 H×W×3 → resultado uint8 del mismo tamaño."""
    caja = figura(rgb) if getattr(net, "figura", False) else None
    x0, y0, x1, y1 = caja or (0, 0, rgb.shape[1], rgb.shape[0])
    zona = rgb[y0:y1, x0:x1]
    c = correccion(net, zona, lado, dispositivo)
    c = cv2.resize(c, (zona.shape[1], zona.shape[0]), interpolation=cv2.INTER_LINEAR)
    if caja:
        c = c * _difuminado(zona.shape[0], zona.shape[1], 0.02 * max(zona.shape[:2]))
    out = rgb.astype(np.float32) / 255
    out[y0:y1, x0:x1] += fuerza * c
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
