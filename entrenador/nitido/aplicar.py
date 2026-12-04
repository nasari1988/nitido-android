"""Aplicar el modelo a una foto completa: se reduce y rellena como al entrenar, el modelo da la
corrección y esa corrección se agranda y se suma a la foto original (nada pierde nitidez)."""
import cv2
import numpy as np

from .preparar import entrada_modelo


def correccion(net, rgb, lado, dispositivo):
    import torch
    x, (ar, iz, h, w) = entrada_modelo(rgb, lado)
    with torch.no_grad():
        t = torch.from_numpy(x)[None].to(dispositivo)
        c = net(t)[0].float().cpu().numpy().transpose(1, 2, 0)
    return c[ar:ar + h, iz:iz + w]


def aplicar(net, rgb, lado, dispositivo="cpu", fuerza=1.0):
    """rgb uint8 H×W×3 → resultado uint8 del mismo tamaño."""
    c = correccion(net, rgb, lado, dispositivo)
    c = cv2.resize(c, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    out = rgb.astype(np.float32) / 255 + fuerza * c
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
