"""Motor interno de Agua Loa S.A.C.

Cada pedido que entra evalúa, en este orden:
  1. Stock de producto terminado (PT).
  2. Stock en proceso (WIP).
  3. Explosión de materia prima (BOM) y detección de faltantes.
  4. Órdenes de compra (OC) automáticas, con el tiempo de entrega del proveedor.
  5. Programación de estaciones E1-E7 y hora estimada de entrega (hora de Lima).
  6. Ingreso neto, costo y margen del pedido.

Las tablas llevan el prefijo v3_ para no chocar con las de la versión anterior.
"""
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

LIMA_TZ = ZoneInfo("America/Lima")
IGV = 1.18  # los precios de venta ya incluyen IGV
ESTADOS = ["Pendiente", "En preparación", "En ruta de reparto", "Entregado"]
VENTANA = (8, 18)  # horas de reparto

ESTACIONES = [
    ("E1", "Recepción e inspección", 10),
    ("E2", "Soplado PET", 15),
    ("E3", "Lavado de bidones", 15),
    ("E4", "Purificación y llenado", 20),
    ("E5", "Control de calidad", 10),
    ("E6", "Almacén", 10),
    ("E7", "Despacho y entrega", 30),
]
RUTAS = {"b": {"E1", "E2", "E4", "E5", "E6", "E7"}, "d": {"E1", "E3", "E4", "E5", "E6", "E7"}}
RUTA_BASE = {"E1", "E4", "E5", "E6", "E7"}


def hora_real_lima():
    return datetime.now(LIMA_TZ)


def _en_ventana(dt):
    if dt.hour < VENTANA[0]:
        return dt.replace(hour=VENTANA[0], minute=0, second=0, microsecond=0)
    if dt.hour >= VENTANA[1]:
        return (dt + timedelta(days=1)).replace(hour=VENTANA[0], minute=0, second=0, microsecond=0)
    return dt


def _texto(dt):
    return dt.strftime("%d/%m/%Y %H:%M")


ESQUEMA = """
CREATE TABLE IF NOT EXISTS v3_productos(id TEXT PRIMARY KEY, nombre TEXT, precio REAL, unidades_paquete INTEGER,
  precio_mayor REAL, desde INTEGER, stock_pt INTEGER, wip INTEGER, costo_unit REAL, rendimiento REAL, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS v3_insumos(id TEXT PRIMARY KEY, nombre TEXT, unidad TEXT, stock REAL, proveedor TEXT,
  lead_min INTEGER, costo REAL, lote_min REAL);
CREATE TABLE IF NOT EXISTS v3_bom(producto_id TEXT, insumo_id TEXT, cantidad REAL, PRIMARY KEY(producto_id, insumo_id));
CREATE TABLE IF NOT EXISTS v3_oc(id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT, insumo_id TEXT, insumo TEXT, cantidad REAL,
  proveedor TEXT, lead_min INTEGER, monto REAL, estado TEXT, creada TEXT, pedido TEXT);
CREATE TABLE IF NOT EXISTS v3_clientes(doc TEXT PRIMARY KEY, nombre TEXT, telefono TEXT, direccion TEXT, distrito TEXT);
CREATE TABLE IF NOT EXISTS v3_pedidos(codigo TEXT PRIMARY KEY, creado TEXT, doc TEXT, nombre TEXT, telefono TEXT, distrito TEXT,
  direccion TEXT, fecha_entrega TEXT, franja TEXT, items TEXT, total REAL, costo REAL, margen REAL, estado INTEGER,
  entrega_estimada TEXT, cumple_fecha INTEGER, programacion TEXT, faltantes TEXT, comprobante TEXT, devuelto INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS v3_compras(id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT, proveedor TEXT, detalle TEXT, monto REAL);
"""

# Datos iniciales editables: ajusta stock, proveedores y costos a tu planta real.
PRODUCTOS = [
    ("b", "Botella 625 ml", 15.0, 15, 15.0, 1, 900, 0, 0.62, 20.0),
    ("d", "Bidón 20 L", 20.0, 1, 19.8, 2, 60, 0, 11.5, 0.5),
]
INSUMOS = [
    ("pet", "Preformas PET 625 ml", "unid", 1500, "Proveedor de preformas", 240, 0.30, 1000),
    ("tapa", "Tapas", "unid", 2500, "Proveedor de tapas", 240, 0.05, 2000),
    ("eti", "Etiquetas", "unid", 2500, "Grafica Industrial Pacifico", 30, 0.03, 2000),
    ("prec", "Precinto de seguridad", "unid", 200, "Grafica Industrial Pacifico", 30, 0.02, 500),
    ("agua", "Agua tratada ozonizada (L)", "L", 3000, "Fuente Hidrica Interna", 15, 0.002, 2000),
]
BOM = [("b", "pet", 1), ("b", "tapa", 1), ("b", "eti", 1), ("b", "agua", 0.625),
       ("d", "tapa", 1), ("d", "eti", 1), ("d", "prec", 1), ("d", "agua", 20)]


class MotorAguaLoa:
    def __init__(self, ruta_db):
        self.ruta = ruta_db
        c = sqlite3.connect(self.ruta, timeout=20)
        c.executescript(ESQUEMA)
        if c.execute("SELECT COUNT(*) FROM v3_productos").fetchone()[0] == 0:
            c.executemany("INSERT INTO v3_productos VALUES(?,?,?,?,?,?,?,?,?,?,1)", PRODUCTOS)
            c.executemany("INSERT INTO v3_insumos VALUES(?,?,?,?,?,?,?,?)", INSUMOS)
            c.executemany("INSERT INTO v3_bom VALUES(?,?,?)", BOM)
        c.commit()
        c.close()

    @contextmanager
    def tx(self):
        c = sqlite3.connect(self.ruta, timeout=20, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    # ---------- Público ----------
    def productos_publicos(self):
        with self.tx() as c:
            return [{"id": p["id"], "nombre": p["nombre"], "precio": p["precio"], "unidades_paquete": p["unidades_paquete"],
                     "precio_mayor": p["precio_mayor"], "desde": p["desde"],
                     "disponibles": (p["stock_pt"] + p["wip"]) // p["unidades_paquete"]}
                    for p in c.execute("SELECT * FROM v3_productos WHERE activo=1")]

    def crear_pedido(self, d):
        ahora = hora_real_lima()
        doc = str(d.get("doc", "")).strip()
        tel = str(d.get("telefono", "")).replace(" ", "")
        if len(doc) not in (8, 11) or not doc.isdigit():
            raise ValueError("El DNI debe tener 8 dígitos o el RUC 11.")
        if not str(d.get("nombre", "")).strip() or not str(d.get("direccion", "")).strip():
            raise ValueError("Falta el nombre o la dirección de entrega.")
        if len(tel) != 9 or not tel.isdigit() or tel[0] != "9":
            raise ValueError("El celular debe tener 9 dígitos y empezar con 9.")
        if not d.get("items"):
            raise ValueError("Elige al menos un producto.")
        try:
            fe = datetime.strptime(str(d.get("fecha_entrega", "")), "%Y-%m-%d").replace(tzinfo=LIMA_TZ)
        except ValueError:
            raise ValueError("La fecha de entrega no es válida.")
        if fe.date() < ahora.date():
            raise ValueError("La fecha de entrega no puede ser anterior a hoy.")
        franja = str(d.get("franja") or "08:00 - 10:00")
        hora_fr = int(franja[:2]) if franja[:2].isdigit() else 8

        with self.tx() as c:
            items, total, costo, produce, filas, wip_usado = [], 0.0, 0.0, {}, {}, 0
            for it in d["items"]:
                p = c.execute("SELECT * FROM v3_productos WHERE id=? AND activo=1", (it.get("producto_id"),)).fetchone()
                q = int(it.get("cantidad", 0))
                if not p:
                    raise ValueError("Producto no disponible.")
                if not 1 <= q <= 500:
                    raise ValueError("La cantidad debe estar entre 1 y 500.")
                pu = p["precio_mayor"] if q >= p["desde"] and p["precio_mayor"] < p["precio"] else p["precio"]
                unid = q * p["unidades_paquete"]
                de_pt = min(p["stock_pt"], unid)
                de_wip = min(p["wip"], unid - de_pt)
                fabricar = unid - de_pt - de_wip
                c.execute("UPDATE v3_productos SET stock_pt=stock_pt-?, wip=wip-? WHERE id=?", (de_pt, de_wip, p["id"]))
                wip_usado += de_wip
                if fabricar:
                    produce[p["id"]] = fabricar
                    filas[p["id"]] = p
                items.append({"id": p["id"], "n": p["nombre"], "q": q, "u": p["unidades_paquete"], "x": pu})
                total += q * pu
                costo += unid * p["costo_unit"]

            req = {}
            for pid, und in produce.items():
                for b in c.execute("SELECT insumo_id, cantidad FROM v3_bom WHERE producto_id=?", (pid,)):
                    req[b["insumo_id"]] = req.get(b["insumo_id"], 0) + und * b["cantidad"]
            faltantes, espera = [], 0
            for iid, r in req.items():
                ins = c.execute("SELECT * FROM v3_insumos WHERE id=?", (iid,)).fetchone()
                usar = min(ins["stock"], r)
                c.execute("UPDATE v3_insumos SET stock=stock-? WHERE id=?", (usar, iid))
                falta = r - usar
                if falta > 1e-9:
                    cant = max(math.ceil(falta), ins["lote_min"])
                    n_oc = c.execute("SELECT COUNT(*) FROM v3_oc").fetchone()[0] + 1
                    c.execute("INSERT INTO v3_oc(codigo,insumo_id,insumo,cantidad,proveedor,lead_min,monto,estado,creada) VALUES(?,?,?,?,?,?,?,?,?)",
                              ("OC-%04d" % n_oc, iid, ins["nombre"], cant, ins["proveedor"], ins["lead_min"],
                               round(cant * ins["costo"], 2), "Pendiente", _texto(ahora)))
                    faltantes.append({"insumo": ins["nombre"], "faltan": round(falta, 3), "oc": "OC-%04d" % n_oc,
                                      "proveedor": ins["proveedor"], "lead_min": ins["lead_min"]})
                    espera = max(espera, ins["lead_min"])

            # Programación de estaciones
            etapas = []
            if produce:
                activas = set()
                for pid in produce:
                    activas |= RUTAS.get(pid, RUTA_BASE)
                for cod, nom, m in ESTACIONES:
                    if cod in activas:
                        extra = sum(produce[pid] / max(filas[pid]["rendimiento"], 0.01) for pid in produce) if cod == "E4" else 0
                        etapas.append({"estacion": cod + " " + nom, "min": round(m + extra)})
            else:
                for cod, nom, m in ESTACIONES:
                    if cod in ("E6", "E7") or (cod == "E5" and wip_usado):
                        etapas.append({"estacion": cod + " " + nom, "min": m})
            eta = _en_ventana(ahora + timedelta(minutes=espera + sum(e["min"] for e in etapas)))
            pedido_dt = fe.replace(hour=hora_fr)
            entrega = max(eta, pedido_dt)
            cumple = int(eta.date() <= fe.date())

            codigo = "AL-%04d" % (c.execute("SELECT COUNT(*) FROM v3_pedidos").fetchone()[0] + 1)
            margen = round(total / IGV - costo, 2)
            c.execute("INSERT INTO v3_pedidos VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,0)",
                      (codigo, _texto(ahora), doc, d["nombre"].strip(), tel, d.get("distrito", ""), d["direccion"].strip(),
                       d["fecha_entrega"], franja, json.dumps(items), round(total, 2), round(costo, 2), margen, 0,
                       _texto(entrega), cumple, json.dumps(etapas), json.dumps(faltantes)))
            c.execute("INSERT OR REPLACE INTO v3_clientes VALUES(?,?,?,?,?)",
                      (doc, d["nombre"].strip(), tel, d["direccion"].strip(), d.get("distrito", "")))
        return {"codigo": codigo, "total": round(total, 2), "estado": ESTADOS[0], "entrega_estimada": _texto(entrega),
                "cumple_fecha": bool(cumple), "mensaje": "Pedido registrado. Guarda tu código para ver el estado."}

    def consultar(self, clave):
        clave = clave.strip().upper()
        with self.tx() as c:
            filas = c.execute("SELECT * FROM v3_pedidos WHERE codigo=? OR doc=? ORDER BY rowid DESC", (clave, clave)).fetchall()
        return [{"codigo": o["codigo"], "creado": o["creado"], "total": o["total"], "estado_idx": o["estado"],
                 "estado": ESTADOS[o["estado"]], "entrega_estimada": o["entrega_estimada"],
                 "items": [{"n": i["n"], "q": i["q"]} for i in json.loads(o["items"])]} for o in filas]

    # ---------- Interno ----------
    def resumen_interno(self):
        with self.tx() as c:
            peds = [dict(o) for o in c.execute("SELECT * FROM v3_pedidos ORDER BY rowid DESC")]
            for o in peds:
                o["items"] = json.loads(o["items"])
                o["programacion"] = json.loads(o["programacion"])
                o["faltantes"] = json.loads(o["faltantes"])
                o["comprobante"] = json.loads(o["comprobante"]) if o["comprobante"] else None
                o["estado_texto"] = ESTADOS[o["estado"]]
            ventas = sum(o["total"] for o in peds if o["comprobante"] and not o["devuelto"])
            compras = c.execute("SELECT COALESCE(SUM(monto),0) FROM v3_compras").fetchone()[0]
            return {
                "productos": [dict(r) for r in c.execute("SELECT * FROM v3_productos WHERE activo=1")],
                "insumos": [dict(r) for r in c.execute("SELECT * FROM v3_insumos")],
                "oc": [dict(r) for r in c.execute("SELECT * FROM v3_oc ORDER BY id DESC")],
                "clientes": [dict(r) for r in c.execute("SELECT * FROM v3_clientes ORDER BY nombre")],
                "compras": [dict(r) for r in c.execute("SELECT * FROM v3_compras ORDER BY id DESC")],
                "pedidos": peds,
                "finanzas": {"ventas": round(ventas, 2), "compras": round(compras, 2),
                             "utilidad_estimada": round(ventas / IGV - compras, 2)},
            }

    def cambiar_estado(self, codigo, estado):
        if estado not in range(len(ESTADOS)):
            raise ValueError("Estado no válido.")
        with self.tx() as c:
            if c.execute("UPDATE v3_pedidos SET estado=? WHERE codigo=?", (estado, codigo)).rowcount == 0:
                raise ValueError("Pedido no encontrado.")

    def agregar_cliente(self, d):
        doc = str(d.get("doc", "")).strip()
        if len(doc) not in (8, 11) or not doc.isdigit() or not str(d.get("nombre", "")).strip():
            raise ValueError("Escribe un DNI (8) o RUC (11) y el nombre.")
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO v3_clientes VALUES(?,?,?,?,?)",
                      (doc, d["nombre"].strip(), d.get("telefono", ""), d.get("direccion", ""), d.get("distrito", "")))

    def agregar_producto(self, d):
        nombre, precio = str(d.get("nombre", "")).strip(), float(d.get("precio", 0))
        if not nombre or precio <= 0:
            raise ValueError("Escribe el nombre y un precio mayor que 0.")
        pm = float(d.get("precio_mayor") or precio)
        with self.tx() as c:
            c.execute("INSERT INTO v3_productos VALUES(?,?,?,?,?,?,?,0,?,?,1)",
                      ("p" + str(int(hora_real_lima().timestamp())), nombre, precio, max(1, int(d.get("unidades_paquete", 1))),
                       pm, max(1, int(d.get("desde", 2))), max(0, int(d.get("stock", 0))),
                       float(d.get("costo_unit", 0)), float(d.get("rendimiento", 10))))

    def reponer_producto(self, pid, unidades, wip=0):
        with self.tx() as c:
            if c.execute("UPDATE v3_productos SET stock_pt=stock_pt+?, wip=wip+? WHERE id=?", (max(0, unidades), max(0, wip), pid)).rowcount == 0:
                raise ValueError("Producto no encontrado.")

    def quitar_producto(self, pid):
        with self.tx() as c:
            c.execute("UPDATE v3_productos SET activo=0 WHERE id=?", (pid,))

    def agregar_compra(self, d):
        monto = float(d.get("monto", 0))
        if not str(d.get("proveedor", "")).strip() or not str(d.get("detalle", "")).strip() or monto <= 0:
            raise ValueError("Completa proveedor, detalle y un monto mayor que 0.")
        with self.tx() as c:
            c.execute("INSERT INTO v3_compras(fecha,proveedor,detalle,monto) VALUES(?,?,?,?)",
                      (_texto(hora_real_lima()), d["proveedor"].strip(), d["detalle"].strip(), monto))

    def recibir_oc(self, oc_id):
        with self.tx() as c:
            oc = c.execute("SELECT * FROM v3_oc WHERE id=? AND estado='Pendiente'", (oc_id,)).fetchone()
            if not oc:
                raise ValueError("Orden de compra no encontrada o ya recibida.")
            c.execute("UPDATE v3_oc SET estado='Recibida' WHERE id=?", (oc_id,))
            c.execute("UPDATE v3_insumos SET stock=stock+? WHERE id=?", (oc["cantidad"], oc["insumo_id"]))
            c.execute("INSERT INTO v3_compras(fecha,proveedor,detalle,monto) VALUES(?,?,?,?)",
                      (_texto(hora_real_lima()), oc["proveedor"], oc["codigo"] + " " + oc["insumo"], oc["monto"]))

    def emitir_comprobante(self, codigo):
        with self.tx() as c:
            o = c.execute("SELECT * FROM v3_pedidos WHERE codigo=?", (codigo,)).fetchone()
            if not o or o["comprobante"]:
                raise ValueError("Pedido no encontrado o ya tiene comprobante.")
            fact = len(o["doc"]) == 11
            n = c.execute("SELECT COUNT(*) FROM v3_pedidos WHERE comprobante LIKE ?", ("%" + ("Factura" if fact else "Boleta") + "%",)).fetchone()[0] + 1
            comp = {"tipo": "Factura" if fact else "Boleta", "serie": ("F001-" if fact else "B001-") + "%05d" % n}
            c.execute("UPDATE v3_pedidos SET comprobante=? WHERE codigo=?", (json.dumps(comp), codigo))

    def devolver(self, codigo):
        with self.tx() as c:
            o = c.execute("SELECT * FROM v3_pedidos WHERE codigo=?", (codigo,)).fetchone()
            if not o or not o["comprobante"] or o["devuelto"]:
                raise ValueError("No hay un comprobante vigente para devolver.")
            for i in json.loads(o["items"]):
                c.execute("UPDATE v3_productos SET stock_pt=stock_pt+? WHERE id=?", (i["q"] * i["u"], i["id"]))
            c.execute("UPDATE v3_pedidos SET devuelto=1 WHERE codigo=?", (codigo,))
