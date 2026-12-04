"""«Mandar por Wi-Fi»: un servidor web chico que solo existe mientras el aviso con el QR está abierto.
La dirección lleva una clave al azar de un solo uso: cuando el teléfono bajó los 3 archivos, deja de servir.

El teléfono lee el QR (http://IP:PUERTO/CLAVE/manifest.json), baja el manifiesto y luego cada archivo,
y puede comprobar el sha256 de cada uno."""
import hashlib
import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def ip_local():
    """La IP de esta PC en la red local (no manda nada a internet)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _sha(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class Servidor:
    def __init__(self, archivos, nombre, avisar=lambda t: None, ip=None):
        self.archivos = {Path(a).name: Path(a) for a in archivos}
        self.clave = secrets.token_urlsafe(18)
        self.bajados = set()
        self.avisar = avisar
        self.usado = False
        self.al_terminar = None
        srv = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                partes = self.path.strip("/").split("/")
                if len(partes) != 2 or not secrets.compare_digest(partes[0], srv.clave) or srv.usado:
                    self.send_error(404 if not srv.usado else 410)
                    return
                if partes[1] == "manifest.json":
                    cuerpo = json.dumps(srv.manifiesto, ensure_ascii=False).encode()
                    self._mandar(cuerpo, "application/json")
                    srv.avisar(f"el teléfono {self.client_address[0]} pidió el manifiesto")
                    return
                ruta = srv.archivos.get(partes[1])
                if ruta is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(ruta.stat().st_size))
                self.end_headers()
                with open(ruta, "rb") as f:
                    while True:
                        b = f.read(1 << 20)
                        if not b:
                            break
                        self.wfile.write(b)
                srv.bajados.add(ruta.name)
                srv.avisar(f"bajado: {ruta.name} ({len(srv.bajados)} de {len(srv.archivos)})")
                if srv.bajados == set(srv.archivos):
                    srv.usado = True
                    srv.avisar("el teléfono bajó todo; la clave ya no sirve")
                    if srv.al_terminar:
                        srv.al_terminar()

            def _mandar(self, cuerpo, tipo):
                self.send_response(200)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

        self.httpd = ThreadingHTTPServer(("0.0.0.0", 0), Manejador)
        self.puerto = self.httpd.server_address[1]
        self.ip = ip or ip_local()
        base = f"http://{self.ip}:{self.puerto}/{self.clave}"
        self.url = f"{base}/manifest.json"
        self.manifiesto = {"nombre": nombre, "formato": 1,
                           "archivos": [{"nombre": n, "tam": p.stat().st_size, "sha256": _sha(p), "url": f"{base}/{n}"}
                                        for n, p in self.archivos.items()]}
        self.hilo = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.hilo.start()
        avisar(f"compartiendo en {self.ip}:{self.puerto} mientras el aviso esté abierto")

    def detener(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.avisar("se dejó de compartir")


def qr_png(texto):
    import io

    import qrcode
    img = qrcode.make(texto, border=2, box_size=8)
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()
