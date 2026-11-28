# AGUA LOA S.A.C. — Sistema Integrado v2

## Que incluye este paquete
1. **Portal Web para Clientes (`frontend/index.html`)**:
   - Reloj en **hora real de Lima (`America/Lima`)**.
   - Solo muestra al cliente lo que le corresponde: registro de pedido, calculo de entrega y rastreo de estado (sin exponer faltantes de insumos, ordenes de compra ni costos internos).
2. **Backend Central + Motor Interno (`backend/main.py` y `backend/motor_agualoa.py`)**:
   - Cada vez que entra un pedido web, evalua automaticamente:
     1. Stock de Producto Terminado (PT).
     2. Stock en proceso (WIP).
     3. Explosion de Materia Prima (BOM) y deteccion de faltantes.
     4. Generacion automatica de Ordenes de Compra (OC) a proveedores con sus tiempos de entrega (*lead times*).
     5. Programacion de estaciones E1-E7, fecha/hora real de entrega, ingresos, costos y margen neto.
3. **Inspeccion Interna en Visual Studio Code (`backend/ver_interno.py`)**:
   - Permite ver desde la terminal de VS Code todo el inventario PT/MP, las ordenes de compra generadas por faltantes y los margenes de cada pedido.
4. **Programas de Escritorio Originales (`originales/agualoa_app.py` y `originales/agua_loa_sistema.py`)**:
   - Conservados intactos en la carpeta `originales/`.

## Como ejecutarlo en Visual Studio Code (Windows)
1. Descomprime este ZIP y abre la carpeta `AGUA_LOA_INTEGRADO` (la que contiene `backend`, `frontend` e `iniciar_api_windows.bat`) en VS Code.
2. Haz doble clic en `iniciar_api_windows.bat` (o ejecutalo en una terminal) y dejalo abierto.
3. Abre una segunda terminal en VS Code (`+`) y ejecuta:
   ```powershell
   python -m http.server 5500 --bind 127.0.0.1 --directory frontend
   ```
4. Abre en Google Chrome: `http://127.0.0.1:5500`
5. Para revisar en Visual Studio Code los insumos, faltantes, ordenes de compra y margenes internos, ejecuta en otra terminal:
   ```powershell
   python backend\ver_interno.py
   ```
