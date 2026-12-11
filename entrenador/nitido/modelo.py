"""El modelo «Mi edición»: una U-Net chica que solo usa operaciones que la NPU hace bien
(convoluciones, ReLU, cambio de tamaño bilineal, concatenar, sumar, promedio global).

Entrada: 1×4×L×L = foto rellenada a cuadrado (RGB 0–1) + máscara (1 = foto, 0 = relleno).
Salida:  1×3×L×L = la CORRECCIÓN (cuánto sube o baja cada color). La app la agranda y la suma a la
foto original a resolución completa, así nada pierde nitidez.
"""
import numpy as np
import torch
import torch.nn.functional as F
from torch import nn


def _bloque(ci, co):
    return nn.Sequential(nn.Conv2d(ci, co, 3, padding=1), nn.ReLU(inplace=True),
                         nn.Conv2d(co, co, 3, padding=1), nn.ReLU(inplace=True))


def _bajar(ci, co):
    return nn.Sequential(nn.Conv2d(ci, co, 3, stride=2, padding=1), nn.ReLU(inplace=True))


class MiEdicion(nn.Module):
    def __init__(self, base=24):
        super().__init__()
        c1, c2, c3, c4 = base, base * 2, base * 3, base * 4
        self.base = base
        self.e1 = _bloque(4, c1)
        self.d1 = _bajar(c1, c2)
        self.e2 = _bloque(c2, c2)
        self.d2 = _bajar(c2, c3)
        self.e3 = _bloque(c3, c3)
        self.d3 = _bajar(c3, c4)
        self.e4 = _bloque(c4, c4)
        self.global_ = nn.Sequential(nn.Conv2d(c4, c4, 1), nn.ReLU(inplace=True))  # tono general de la foto
        self.u3 = _bloque(c4 + c3, c3)
        self.u2 = _bloque(c3 + c2, c2)
        self.u1 = _bloque(c2 + c1, c1)
        self.salida = nn.Conv2d(c1, 3, 1)
        nn.init.normal_(self.salida.weight, std=1e-3)  # empieza casi sin cambiar nada
        nn.init.zeros_(self.salida.bias)

    @staticmethod
    def _subir(x, como):
        # factor fijo ×2 (no el tamaño leído del tensor): así el ONNX no lleva Shape/Slice, que la NPU no quiere.
        # El lado de trabajo siempre es múltiplo de 8, así que los tamaños cuadran.
        return F.interpolate(x, scale_factor=2.0, mode="bilinear", align_corners=False)

    def forward(self, x):
        f1 = self.e1(x)
        f2 = self.e2(self.d1(f1))
        f3 = self.e3(self.d2(f2))
        f4 = self.e4(self.d3(f3))
        f4 = f4 + self.global_(F.adaptive_avg_pool2d(f4, 1))
        y = self.u3(torch.cat([self._subir(f4, f3), f3], 1))
        y = self.u2(torch.cat([self._subir(y, f2), f2], 1))
        y = self.u1(torch.cat([self._subir(y, f1), f1], 1))
        return self.salida(y)


class Transformacion(nn.Module):
    """Generador «pix2pix» para cambiar contenido (por ejemplo, la ropa), entrenado desde cero.
    Más hondo y ancho que MiEdicion (baja hasta 1/16 del tamaño) para poder dibujar formas nuevas.
    Mismas reglas para la NPU: convoluciones, ReLU, cambio de tamaño bilineal ×2, concatenar, sumar y
    promedio global; sin InstanceNorm. Entrega la diferencia sobre la foto, así lo que no cambia se queda."""

    def __init__(self, base=32):
        super().__init__()
        c = [base, base * 2, base * 4, base * 8, base * 8]
        self.base = base
        self.e1 = _bloque(4, c[0])
        self.d1, self.e2 = _bajar(c[0], c[1]), _bloque(c[1], c[1])
        self.d2, self.e3 = _bajar(c[1], c[2]), _bloque(c[2], c[2])
        self.d3, self.e4 = _bajar(c[2], c[3]), _bloque(c[3], c[3])
        self.d4, self.e5 = _bajar(c[3], c[4]), _bloque(c[4], c[4])
        self.global_ = nn.Sequential(nn.Conv2d(c[4], c[4], 1), nn.ReLU(inplace=True))
        self.u4 = _bloque(c[4] + c[3], c[3])
        self.u3 = _bloque(c[3] + c[2], c[2])
        self.u2 = _bloque(c[2] + c[1], c[1])
        self.u1 = _bloque(c[1] + c[0], c[0])
        self.salida = nn.Conv2d(c[0], 3, 1)
        nn.init.normal_(self.salida.weight, std=1e-3)
        nn.init.zeros_(self.salida.bias)

    def forward(self, x):
        s = MiEdicion._subir
        f1 = self.e1(x)
        f2 = self.e2(self.d1(f1))
        f3 = self.e3(self.d2(f2))
        f4 = self.e4(self.d3(f3))
        f5 = self.e5(self.d4(f4))
        f5 = f5 + self.global_(F.adaptive_avg_pool2d(f5, 1))
        y = self.u4(torch.cat([s(f5, f4), f4], 1))
        y = self.u3(torch.cat([s(y, f3), f3], 1))
        y = self.u2(torch.cat([s(y, f2), f2], 1))
        y = self.u1(torch.cat([s(y, f1), f1], 1))
        return self.salida(y)


class Juez(nn.Module):
    """Discriminador PatchGAN: mira la foto por partes (de ~70 px) y dice si cada parte parece un «después»
    real. Solo existe durante el entrenamiento en la PC; nunca va al teléfono."""

    def __init__(self, base=48):
        super().__init__()
        sn = nn.utils.spectral_norm  # mantiene al juez estable con pocos datos
        c = [base, base * 2, base * 4, base * 8]
        self.red = nn.Sequential(
            sn(nn.Conv2d(7, c[0], 4, 2, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[0], c[1], 4, 2, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[1], c[2], 4, 2, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[2], c[3], 4, 1, 1)), nn.LeakyReLU(0.2, True),
            sn(nn.Conv2d(c[3], 1, 4, 1, 1)))

    def forward(self, antes_y_mascara, despues):
        return self.red(torch.cat([antes_y_mascara, despues], 1))


# ── Reusado de tu proyecto anterior (Estudio IA, model.py): U-Net pix2pix de 8 niveles con InstanceNorm,
# LeakyReLU, convoluciones transpuestas, dropout en el fondo y salida «solo la diferencia» que empieza casi
# como copia exacta. Cambios: entra la máscara como 4.º canal y la diferencia se da en escala 0–1.
def _iniciar_pesos(m):
    if isinstance(m, (nn.Conv2d, nn.ConvTranspose2d)):
        nn.init.normal_(m.weight, 0.0, 0.02)
    elif isinstance(m, nn.InstanceNorm2d) and m.weight is not None:
        nn.init.normal_(m.weight, 1.0, 0.02)
        nn.init.zeros_(m.bias)


def _baja(ci, co, norma=True):
    capas = [nn.Conv2d(ci, co, 4, 2, 1, bias=not norma)]
    if norma:
        capas.append(nn.InstanceNorm2d(co, affine=True))
    return nn.Sequential(*capas, nn.LeakyReLU(0.2, inplace=True))


class _Sube(nn.Module):
    def __init__(self, ci, co, dropout=0.0):
        super().__init__()
        capas = [nn.ConvTranspose2d(ci, co, 4, 2, 1, bias=False), nn.InstanceNorm2d(co, affine=True)]
        if dropout:
            capas.append(nn.Dropout(dropout))
        self.red = nn.Sequential(*capas, nn.ReLU(inplace=True))

    def forward(self, x, salto):
        return torch.cat([self.red(x), salto], 1)


class Pix2Pix(nn.Module):
    """Generador de tu proyecto anterior (ngf = base; tu proyecto usaba 64). Baja 8 veces: el lado de trabajo
    debe ser múltiplo de 256 (512, 768, 1024)."""
    MULTIPLO = 256

    def __init__(self, base=64, salidas=3):
        super().__init__()
        g = base
        self.base = g
        self.d1 = nn.Sequential(nn.Conv2d(4, g, 4, 2, 1), nn.LeakyReLU(0.2, inplace=True))
        self.d2, self.d3, self.d4 = _baja(g, g * 2), _baja(g * 2, g * 4), _baja(g * 4, g * 8)
        self.d5, self.d6, self.d7 = _baja(g * 8, g * 8), _baja(g * 8, g * 8), _baja(g * 8, g * 8)
        self.d8 = _baja(g * 8, g * 8, norma=False)
        self.u1 = _Sube(g * 8, g * 8, 0.5)
        self.u2 = _Sube(g * 16, g * 8, 0.5)
        self.u3 = _Sube(g * 16, g * 8, 0.5)
        self.u4 = _Sube(g * 16, g * 8)
        self.u5 = _Sube(g * 16, g * 4)
        self.u6 = _Sube(g * 8, g * 2)
        self.u7 = _Sube(g * 4, g)
        self.u8 = nn.ConvTranspose2d(g * 2, salidas, 4, 2, 1)
        self.apply(_iniciar_pesos)
        with torch.no_grad():  # iniciar_residual_identidad: al empezar, casi una copia exacta de la foto
            self.u8.weight.mul_(0.01)
            self.u8.bias.zero_()

    def forward(self, x):
        e1 = self.d1(x); e2 = self.d2(e1); e3 = self.d3(e2); e4 = self.d4(e3)  # noqa: E702
        e5 = self.d5(e4); e6 = self.d6(e5); e7 = self.d7(e6); e8 = self.d8(e7)  # noqa: E702
        y = self.u1(e8, e7); y = self.u2(y, e6); y = self.u3(y, e5); y = self.u4(y, e4)  # noqa: E702
        y = self.u5(y, e3); y = self.u6(y, e2); y = self.u7(y, e1)  # noqa: E702
        return torch.tanh(self.u8(y))  # la diferencia, entre −1 y 1


class JuezPix2Pix(nn.Module):
    """El discriminador PatchGAN 70×70 de tu proyecto anterior (con InstanceNorm). Solo en la PC."""

    def __init__(self, base=64):
        super().__init__()
        c = base
        self.red = nn.Sequential(
            nn.Conv2d(7, c, 4, 2, 1), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c, c * 2, 4, 2, 1, bias=False), nn.InstanceNorm2d(c * 2), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c * 2, c * 4, 4, 2, 1, bias=False), nn.InstanceNorm2d(c * 4), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c * 4, c * 8, 4, 1, 1, bias=False), nn.InstanceNorm2d(c * 8), nn.LeakyReLU(0.2, True),
            nn.Conv2d(c * 8, 1, 4, 1, 1))
        self.apply(_iniciar_pesos)

    def forward(self, antes_y_mascara, despues, rasgos=False):
        y = torch.cat([antes_y_mascara, despues], 1)
        if not rasgos:
            return self.red(y)
        vistos = []
        for capa in self.red:
            y = capa(y)
            if isinstance(capa, nn.LeakyReLU):
                vistos.append(y)
        return y, vistos


class JuezDoble(nn.Module):
    """Dos jueces como en pix2pixHD: uno ve la foto a tamaño completo (detalle: telas, franjas) y otro a la
    mitad (la prenda entera). Devuelve, por juez, su veredicto y lo que «vio» en cada capa (para el pareo de
    rasgos: el modelo debe hacer que el juez vea en su foto lo mismo que en tu «después»). Solo en la PC."""

    def __init__(self, base=64):
        super().__init__()
        self.completo, self.mitad = JuezPix2Pix(base), JuezPix2Pix(base)

    def forward(self, antes_y_mascara, despues):
        salida = [self.completo(antes_y_mascara, despues, True)]
        a2 = F.avg_pool2d(antes_y_mascara, 3, 2, 1, count_include_pad=False)
        d2 = F.avg_pool2d(despues, 3, 2, 1, count_include_pad=False)
        salida.append(self.mitad(a2, d2, True))
        return salida


class _Arriba(nn.Module):
    """Sube ×2 (convolución transpuesta), junta con el salto del codificador y mezcla."""

    def __init__(self, ci, cs, co, dropout=0.0):
        super().__init__()
        capas = [nn.ConvTranspose2d(ci, co, 4, 2, 1, bias=False), nn.InstanceNorm2d(co, affine=True)]
        if dropout:
            capas.append(nn.Dropout(dropout))
        self.sube = nn.Sequential(*capas, nn.ReLU(inplace=True))
        self.mezcla = nn.Sequential(nn.Conv2d(co + cs, co, 3, 1, 1, bias=False), nn.InstanceNorm2d(co, affine=True),
                                    nn.ReLU(inplace=True))

    def forward(self, x, salto):
        return self.mezcla(torch.cat([self.sube(x), salto], 1))


class ResNetUNet(nn.Module):
    """Parte de un modelo existente: el codificador es una ResNet-34 ya entrenada (timm resnet34.a1_in1k,
    ver terceros.py); el decodificador es como el de tu pix2pix (convoluciones transpuestas, InstanceNorm,
    dropout, «solo la diferencia» que empieza casi como copia). Sus BatchNorm quedan fijas (no aprenden
    estadísticas con lote 1) y al convertir se funden con las convoluciones. Lado múltiplo de 32."""
    MULTIPLO = 32
    MEDIA = (0.485, 0.456, 0.406)
    DESV = (0.229, 0.224, 0.225)

    def __init__(self, base=32, salidas=3):
        super().__init__()
        from torchvision.models import resnet34
        self.base = base
        r = resnet34(weights=None)
        # 4 canales: RGB + máscara; el canal de la máscara empieza en cero (no estorba a lo aprendido)
        self.conv1 = nn.Conv2d(4, 64, 7, 2, 3, bias=False)
        self.bn1, self.maxpool = r.bn1, r.maxpool
        self.layer1, self.layer2, self.layer3, self.layer4 = r.layer1, r.layer2, r.layer3, r.layer4
        # normalizar la foto como la espera la ResNet, con una convolución 1×1 fija (la NPU no ve recortes de
        # canales); la máscara pasa igual
        self.normalizar = nn.Conv2d(4, 4, 1)
        with torch.no_grad():
            self.normalizar.weight.zero_()
            for c in range(3):
                self.normalizar.weight[c, c] = 1.0 / self.DESV[c]
                self.normalizar.bias[c] = -self.MEDIA[c] / self.DESV[c]
            self.normalizar.weight[3, 3] = 1.0
            self.normalizar.bias[3] = 0.0
        for q in self.normalizar.parameters():
            q.requires_grad_(False)
        self.a4 = _Arriba(512, 256, 256, 0.5)
        self.a3 = _Arriba(256, 128, 128, 0.5)
        self.a2 = _Arriba(128, 64, 64)
        self.a1 = _Arriba(64, 64, 64)
        self.a0 = _Arriba(64, 4, base)
        self.salida = nn.Conv2d(base, salidas, 3, 1, 1)
        for m in list(self.a4.modules()) + list(self.a3.modules()) + list(self.a2.modules()) + \
                list(self.a1.modules()) + list(self.a0.modules()):
            _iniciar_pesos(m)
        with torch.no_grad():
            nn.init.normal_(self.salida.weight, 0.0, 0.0002)
            self.salida.bias.zero_()
            self.conv1.weight.normal_(0, 0.02)

    def codificador(self):
        return [self.conv1, self.bn1, self.layer1, self.layer2, self.layer3, self.layer4]

    def cargar_existente(self, pesos):
        """Copia los pesos de la ResNet-34 existente al codificador. Devuelve cuántos tensores se copiaron."""
        estado, n = self.state_dict(), 0
        for k, v in pesos.items():
            if k.startswith("fc.") or k.endswith("num_batches_tracked"):
                continue
            t = torch.from_numpy(np.array(v, copy=True))
            if k == "conv1.weight":
                estado[k][:, :3] = t
                estado[k][:, 3:] = 0
                n += 1
            elif k in estado and estado[k].shape == t.shape:
                estado[k].copy_(t.to(estado[k].dtype))
                n += 1
            else:
                raise RuntimeError(f"el modelo existente no encaja: {k} {tuple(t.shape)}")
        self.load_state_dict(estado)
        return n

    def train(self, modo=True):
        super().train(modo)
        for m in self.modules():  # BatchNorm del codificador: siempre con las estadísticas aprendidas
            if isinstance(m, nn.BatchNorm2d):
                m.eval()
        return self

    def forward(self, x):
        e0 = torch.relu(self.bn1(self.conv1(self.normalizar(x))))  # /2, 64
        e1 = self.layer1(self.maxpool(e0))  # /4, 64
        e2 = self.layer2(e1)  # /8, 128
        e3 = self.layer3(e2)  # /16, 256
        e4 = self.layer4(e3)  # /32, 512
        y = self.a4(e4, e3)
        y = self.a3(y, e2)
        y = self.a2(y, e1)
        y = self.a1(y, e0)
        y = self.a0(y, x)
        return torch.tanh(self.salida(y))

    def para_exportar(self):
        """Copia con cada BatchNorm fundida en su convolución (la NPU no ve BatchNorm)."""
        import copy

        from torch.nn.utils.fusion import fuse_conv_bn_eval
        m = copy.deepcopy(self).eval()

        def fundir(mod):
            for nombre, hijo in list(mod.named_children()):
                fundir(hijo)
            hijos = dict(mod.named_children())
            pares = [("conv1", "bn1"), ("conv2", "bn2")]
            for c, b in pares:
                if c in hijos and b in hijos and isinstance(hijos[b], nn.BatchNorm2d):
                    setattr(mod, c, fuse_conv_bn_eval(hijos[c], hijos[b]))
                    setattr(mod, b, nn.Identity())
            if "downsample" in hijos and isinstance(hijos["downsample"], nn.Sequential) \
                    and len(hijos["downsample"]) == 2:
                ds = hijos["downsample"]
                mod.downsample = fuse_conv_bn_eval(ds[0], ds[1])
        fundir(m)
        return m


# ── 🌀 Deformación (de tu proyecto anterior: GeneradorDeformacion, deformar, malla_base) ──
def malla_base(n, h, w, device, dtype=torch.float32):
    """Coordenadas normalizadas [-1, 1] (x, y), n × h × w × 2."""
    ys = torch.linspace(-1.0 + 1.0 / h, 1.0 - 1.0 / h, h, device=device, dtype=dtype)
    xs = torch.linspace(-1.0 + 1.0 / w, 1.0 - 1.0 / w, w, device=device, dtype=dtype)
    gy, gx = torch.meshgrid(ys, xs, indexing="ij")
    return torch.stack((gx, gy), dim=-1).unsqueeze(0).expand(n, h, w, 2)


def deformar(img, flujo):
    """Mueve los píxeles de img según flujo (n × 2 × h × w; 1.0 = media imagen). Cada píxel de salida toma el
    color de (posición + flujo); fuera de la imagen se repite la orilla."""
    n, _c, h, w = img.shape
    malla = malla_base(n, h, w, img.device, img.dtype) + flujo.permute(0, 2, 3, 1).to(img.dtype)
    return F.grid_sample(img, malla, mode="bilinear", padding_mode="border", align_corners=False)


class Deformacion(nn.Module):
    """🌀 Como tu «⭐ Recomendado: silueta natural»: la red da 5 canales, 2 de movimiento (hasta ±max_desp de
    media imagen) y 3 de color (hasta ±max_color). La foto se forma moviendo los píxeles reales y sumando un
    poco de color, así la piel y la tela conservan su nitidez. La NPU solo calcula los 5 canales; mover los
    píxeles lo hace la app (aquí y en el teléfono), porque grid_sample no es para la NPU."""

    def __init__(self, base=32, red="resnet34", max_desp=0.10, max_color=0.10):
        super().__init__()
        self.red = ResNetUNet(base, salidas=5) if red == "resnet34" else Pix2Pix(base, salidas=5)
        self.base, self.MULTIPLO = self.red.base, self.red.MULTIPLO
        self.register_buffer("limites", torch.tensor([float(max_desp), float(max_color)]))
        with torch.no_grad():  # al empezar no mueve nada (como iniciar_residual_identidad)
            ultima = self.red.salida if hasattr(self.red, "salida") else self.red.u8
            ultima.weight.mul_(0.1)

    def forward(self, x):
        return self.red(x)  # 5 canales en −1..1 (lo que sale de la NPU)

    def separar(self, salida):
        return salida[:, :2] * self.limites[0], salida[:, 2:5] * self.limites[1]

    def poner_limites(self, max_desp, max_color):
        self.limites.copy_(torch.tensor([float(max_desp), float(max_color)], device=self.limites.device))

    def codificador(self):
        return self.red.codificador() if hasattr(self.red, "codificador") else []

    def cargar_existente(self, pesos):
        return self.red.cargar_existente(pesos)

    def para_exportar(self):
        return self.red.para_exportar() if hasattr(self.red, "para_exportar") else self.red


class Cascada(nn.Module):
    """Plan «forma y luego color» (como tus planes por fases): primero 🌀 estira o mueve la foto real (sin color),
    después otra red pinta color y tela sobre la foto ya estirada. Se entrenan por fases: en la 1.ª solo la
    forma; en la 2.ª la forma queda fija y aprende el color. Para el teléfono son dos modelos: la app aplica el
    movimiento entre los dos."""

    def __init__(self, base=32, red="resnet34", max_desp=0.10):
        super().__init__()
        self.forma = Deformacion(base, red, max_desp, 0.0)
        self.color = ResNetUNet(base) if red == "resnet34" else Pix2Pix(base)
        self.base, self.MULTIPLO = self.forma.base, self.forma.MULTIPLO
        self.register_buffer("fase", torch.tensor(1))

    def forward(self, x):
        return self.forma(x)  # (para exportar se usan las dos partes por separado)

    def codificador(self):
        return list(self.forma.codificador()) + (list(self.color.codificador()) if hasattr(self.color, "codificador")
                                                 else [])

    def cargar_existente(self, pesos):
        n = self.forma.cargar_existente(pesos)
        if hasattr(self.color, "cargar_existente"):
            self.color.cargar_existente(pesos)
        return n

    def poner_fase(self, fase):
        self.fase.fill_(int(fase))
        for q in self.forma.parameters():
            q.requires_grad_(fase == 1)
        for q in self.color.parameters():
            q.requires_grad_(fase == 2)


def predecir(net, x, limite=None):
    """La foto que propone el modelo (sin recortar a 0–1) y, si es 🌀, (flujo, color).
    `limite` (n×1×h×w, 0–1): dónde puede cambiar (la silueta)."""
    if isinstance(net, Cascada):
        estirada, (flujo, _) = predecir(net.forma, x, limite)
        if int(net.fase) == 1:
            return estirada, (flujo, torch.zeros_like(estirada))
        x2 = torch.cat([estirada.clamp(0, 1), x[:, 3:4].float()], 1)
        c = net.color(x2).float()
        c = c if limite is None else c * limite
        return estirada + c, (flujo, torch.zeros_like(estirada))
    salida = net(x).float()
    if isinstance(net, Deformacion):
        flujo, color = net.separar(salida)
        if limite is not None:
            flujo, color = flujo * limite, color * limite
        return deformar(x[:, :3].float(), flujo) + color, (flujo, color)
    corr = salida if limite is None else salida * limite
    return x[:, :3].float() + corr, None


TIPOS = {"color": MiEdicion, "transformacion": Pix2Pix, "deformacion": Deformacion, "forma_color": Cascada}
# modelos de transformación guardados antes del 6-dic-2026 (sin «arq»): la red propia de 5 niveles
ARQUITECTURAS = {"pix2pix": Pix2Pix, "unet5": Transformacion, "mi_edicion": MiEdicion, "resnet34": ResNetUNet,
                 "deform_resnet34": lambda base=32: Deformacion(base, "resnet34"),
                 "deform_pix2pix": lambda base=64: Deformacion(base, "pix2pix"),
                 "cascada_resnet34": lambda base=32: Cascada(base, "resnet34"),
                 "cascada_pix2pix": lambda base=64: Cascada(base, "pix2pix")}


def crear(tipo="color", base=None, arq=None):
    clase = ARQUITECTURAS[arq] if arq else TIPOS[tipo]
    return clase(base) if base else clase()


def arq_de(modelo):
    if isinstance(modelo, Cascada):
        return "cascada_resnet34" if isinstance(modelo.color, ResNetUNet) else "cascada_pix2pix"
    if isinstance(modelo, Deformacion):
        return "deform_resnet34" if isinstance(modelo.red, ResNetUNet) else "deform_pix2pix"
    return {Pix2Pix: "pix2pix", Transformacion: "unet5", MiEdicion: "mi_edicion", ResNetUNet: "resnet34"}[type(modelo)]


def juez_para(modelo):
    return JuezDoble() if isinstance(modelo, (Pix2Pix, ResNetUNet, Deformacion, Cascada)) else Juez()


def multiplo(tipo, arq=None):
    if (arq or "").startswith(("deform_", "cascada_")):
        return ResNetUNet.MULTIPLO if arq.endswith("resnet34") else Pix2Pix.MULTIPLO
    return getattr(ARQUITECTURAS[arq] if arq else TIPOS[tipo], "MULTIPLO", 8)


def aplicar_correccion(x, correccion, limite=None):
    """La foto (canales 0–2 de la entrada) más la corrección, dentro de 0–1.
    Con `limite` (1×1×L×L, 0–1) la corrección solo actúa dentro de la silueta."""
    if limite is not None:
        correccion = correccion * limite
    return (x[:, :3] + correccion).clamp(0, 1)


# ---------- silueta (de tu proyecto anterior: mascara_cuerpo; allá el fondo era blanco) ----------
# Va fuera de la red, en el código de la app (aquí y en el teléfono): solo comparar colores y agrandar una
# máscara. Sin modelos de terceros.
def fondo(antes):
    """Color del fondo (mediana de la orilla del cuadro) y si es liso (≥ 80 % de la orilla parecida)."""
    orilla = torch.cat([antes[:, :, :4].flatten(2), antes[:, :, -4:].flatten(2),
                        antes[:, :, :, :4].flatten(2), antes[:, :, :, -4:].flatten(2)], 2)
    ref = orilla.median(2).values[..., None, None]
    liso = ((orilla - ref[..., 0]).abs().amax(1) < 0.08).float().mean(1) >= 0.8
    return ref, liso


def silueta(img, ref, umbral=0.08, ancho=0.02):
    """1 = cuerpo, 0 = fondo, suave en el contorno."""
    return torch.sigmoid(((img - ref).abs().amax(1, keepdim=True) - umbral) / ancho)


def interior_cuerpo(antes, persona=None, banda=0.06):
    """De tu proyecto anterior (mascara_interior): el cuerpo sin una franja de `banda` junto al contorno.
    None si en ninguna foto del lote se sabe dónde está la persona."""
    ref, liso = fondo(antes)
    cuerpo = (silueta(antes, ref) > 0.5).float()
    sabe = liso
    if persona is not None:
        tiene = persona.flatten(1).amin(1) >= 0
        cuerpo = torch.where(tiene[:, None, None, None], (persona > 0.5).float(), cuerpo)
        sabe = liso | tiene
    if not bool(sabe.any()):
        return None
    k = max(1, round(banda * antes.shape[-1]))
    fuera = 1.0 - cuerpo
    fuera = F.max_pool2d(F.max_pool2d(fuera, (1, 2 * k + 1), 1, (0, k)), (2 * k + 1, 1), 1, (k, 0))
    return (1.0 - fuera) * sabe.float()[:, None, None, None]


MARGEN_SILUETA = 0.04  # cuánto puede salirse el cambio del contorno del «antes» (fracción del lado)


def limite_silueta(antes, persona=None, margen=MARGEN_SILUETA):
    """Dónde puede cambiar la foto: la silueta del «antes» agrandada un margen y con la orilla suave.
    `persona` (B×1×L×L) viene de MediaPipe; donde vale −1 no se sabe y se usa el fondo liso.
    Si no hay ni persona ni fondo liso, toda la foto."""
    ref, liso = fondo(antes)
    cuerpo = (silueta(antes, ref) > 0.5).float()
    if persona is not None:
        tiene = persona.flatten(1).amin(1) >= 0
        cuerpo = torch.where(tiene[:, None, None, None], (persona > 0.5).float(), cuerpo)
        liso = liso | tiene
    # agrandar y suavizar en dos pasadas (a lo ancho y a lo alto): mismo resultado que un cuadro de
    # (2r+1)², pero cientos de veces más rápido con márgenes grandes
    r = max(1, round(margen * antes.shape[-1]))
    cuerpo = F.max_pool2d(F.max_pool2d(cuerpo, (1, 2 * r + 1), 1, (0, r)), (2 * r + 1, 1), 1, (r, 0))
    s = max(1, r // 2)
    cuerpo = F.avg_pool2d(cuerpo, (1, 2 * s + 1), 1, (0, s), count_include_pad=False)
    cuerpo = F.avg_pool2d(cuerpo, (2 * s + 1, 1), 1, (s, 0), count_include_pad=False)
    return torch.where(liso[:, None, None, None], cuerpo, torch.ones_like(cuerpo))


def parametros(m):
    return sum(p.numel() for p in m.parameters())


def tipo_de(modelo):
    if isinstance(modelo, Cascada):
        return "forma_color"
    if isinstance(modelo, Deformacion):
        return "deformacion"
    return "transformacion" if isinstance(modelo, (Transformacion, Pix2Pix, ResNetUNet)) else "color"


def guardar(ruta, modelo, extra=None):
    datos = {"tipo": tipo_de(modelo), "arq": arq_de(modelo), "base": modelo.base, "estado": modelo.state_dict()}
    if extra:
        datos.update(extra)
    tmp = str(ruta) + ".tmp"
    torch.save(datos, tmp)
    import os
    os.replace(tmp, ruta)


def cargar(ruta, dispositivo="cpu"):
    datos = torch.load(ruta, map_location=dispositivo, weights_only=True)
    tipo = datos.get("tipo", "color")
    arq = datos.get("arq") or ("unet5" if tipo == "transformacion" else "mi_edicion")
    m = crear(tipo, int(datos.get("base", 24)), arq)
    m.load_state_dict(datos["estado"])
    m.figura = bool(datos.get("figura", False))  # entrenado recortado a la figura (ver aplicar.py)
    m.limite_silueta = bool(datos.get("limite_silueta", False))  # el cambio solo dentro de la silueta
    m.margen_silueta = float(datos.get("margen_silueta", MARGEN_SILUETA))
    m.persona = bool(datos.get("persona", False))  # entrenado con la persona de MediaPipe
    return m.to(dispositivo).eval(), datos
