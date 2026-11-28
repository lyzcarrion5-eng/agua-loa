"""Inspección interna de Agua Loa desde la terminal de VS Code.

Uso (desde la carpeta AGUA_LOA_INTEGRADO):   python backend\\ver_interno.py
Muestra inventario, insumos, órdenes de compra, procesos E1-E7 por pedido y finanzas.
"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from backend.motor_agualoa import MotorAguaLoa  # noqa: E402

DB = os.environ.get("DATABASE_PATH") or os.path.join(RAIZ, "backend", "agualoa_compartida.db")


def linea(titulo):
    print("\n" + titulo)
    print("-" * len(titulo))


def main():
    r = MotorAguaLoa(DB).resumen_interno()

    linea("1. PRODUCTO TERMINADO (PT) Y EN PROCESO (WIP)")
    for p in r["productos"]:
        print("  - %s: PT %s unid. | WIP %s unid. | precio S/ %.2f (paquete de %s)"
              % (p["nombre"], p["stock_pt"], p["wip"], p["precio"], p["unidades_paquete"]))

    linea("2. MATERIA PRIMA (MP)")
    for i in r["insumos"]:
        print("  - %s: %.1f %s | Proveedor: %s (lead time: %s min)"
              % (i["nombre"], i["stock"], i["unidad"], i["proveedor"], i["lead_min"]))

    linea("3. ORDENES DE COMPRA POR FALTANTES")
    if not r["oc"]:
        print("  (Ninguna orden de compra; hay insumos suficientes)")
    for o in r["oc"]:
        print("  - %s [%s] %s: %.0f | %s | llega en %s min | S/ %.2f"
              % (o["codigo"], o["estado"], o["insumo"], o["cantidad"], o["proveedor"], o["lead_min"], o["monto"]))

    linea("4. PEDIDOS EN OPERACION INTERNA (E1-E7 Y MARGENES)")
    if not r["pedidos"]:
        print("  (Aun no hay pedidos registrados)")
    for o in r["pedidos"]:
        detalle = " + ".join("%s x %s" % (i["q"], i["n"]) for i in o["items"])
        print("\n  %s | %s | %s | %s" % (o["codigo"], o["nombre"], detalle, o["estado_texto"]))
        print("    Total S/ %.2f | Costo S/ %.2f | Margen neto S/ %.2f | Entrega est.: %s"
              % (o["total"], o["costo"], o["margen"], o["entrega_estimada"]))
        print("    Proceso: " + " > ".join("%s (%s min)" % (e["estacion"], e["min"]) for e in o["programacion"]))
        for f in o["faltantes"]:
            print("    Faltante: %s (%s) -> %s, llega en %s min" % (f["insumo"], f["faltan"], f["oc"], f["lead_min"]))

    f = r["finanzas"]
    linea("5. FINANZAS")
    print("  Ventas con comprobante: S/ %.2f | Compras: S/ %.2f | Utilidad estimada: S/ %.2f"
          % (f["ventas"], f["compras"], f["utilidad_estimada"]))


if __name__ == "__main__":
    main()
