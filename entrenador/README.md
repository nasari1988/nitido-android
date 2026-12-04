# Nítido Entrenador

App de escritorio (PySide6) que entrena modelos de foto con tus pares antes/después, los convierte
para la NPU del Poco F7 y los manda al teléfono. Tus fotos nunca salen de la PC.

## Abrir

```
python3 nitido_entrenador.py
```

La primera vez crea `.venv` en esta carpeta, instala PySide6, abre la ventana «Preparando el
Entrenador» e instala ahí PyTorch con la CUDA que acepte tu driver y lo demás de `requisitos.txt`
(con versiones fijas). Revisa que PyTorch vea la GTX 1650 y crea el acceso «Nítido Entrenador» en el
menú de aplicaciones. Las siguientes veces abre directo.

- `--reinstalar`: vuelve a preparar el entorno.
- Si la tarjeta no aparece, la ventana explica qué hacer (modo de gráficos de Pop!_OS, driver) y
  permite seguir solo con el procesador.
- Lo que pasa en la preparación queda en `registros/` y también sale en la terminal.

## Qué no sube a GitHub

`.venv/`, `.venv-sdk/`, `proyectos/` (tus fotos y modelos), `sdk/` (Qualcomm) y `registros/`.

## Fases

0. Arranque (esta)
1. Ventana con los 5 pasos y menús
2. Monitor del equipo
3. Preparación automática de pares y entrenamiento
4. Conversión para la NPU (QAIRT 2.42.0.251225, v73)
5. Envío por Wi-Fi con QR
