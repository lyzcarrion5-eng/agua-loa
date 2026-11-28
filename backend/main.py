"""API central de Agua Loa S.A.C.

Se ejecuta igual que antes:  uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
Variables de entorno: AGUALOA_ADMIN_KEY, DATABASE_PATH, CORS_ORIGINS.
"""
import hmac
import os
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from backend.motor_agualoa import ESTADOS, MotorAguaLoa, hora_real_lima

DB = os.environ.get("DATABASE_PATH") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "agualoa_compartida.db")
ADMIN_KEY = os.environ.get("AGUALOA_ADMIN_KEY", "")
ORIGENES = [o.strip() for o in os.environ.get("CORS_ORIGINS", "http://127.0.0.1:5500,http://localhost:5500").split(",") if o.strip()]

motor = MotorAguaLoa(DB)
app = FastAPI(title="Agua Loa API", version="3.0")
app.add_middleware(CORSMiddleware, allow_origins=ORIGENES, allow_methods=["GET", "POST", "PATCH", "DELETE"],
                   allow_headers=["Content-Type", "X-Admin-Key"])


def admin(x_admin_key: str = Header(default="")):
    if not ADMIN_KEY:
        raise HTTPException(503, "Falta configurar AGUALOA_ADMIN_KEY en el servidor.")
    if not hmac.compare_digest(x_admin_key.encode(), ADMIN_KEY.encode()):
        raise HTTPException(401, "Clave de administrador incorrecta.")


def correr(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(422, str(e))


class Item(BaseModel):
    producto_id: str
    cantidad: int


class PedidoIn(BaseModel):
    doc: str
    nombre: str
    telefono: str
    distrito: str = ""
    direccion: str
    fecha_entrega: str
    franja: str = "08:00 - 10:00"
    items: List[Item]


class ClienteIn(BaseModel):
    doc: str
    nombre: str
    telefono: str = ""
    direccion: str = ""
    distrito: str = ""


class ProductoIn(BaseModel):
    nombre: str
    precio: float
    unidades_paquete: int = 1
    precio_mayor: Optional[float] = None
    desde: int = 2
    stock: int = 0
    costo_unit: float = 0
    rendimiento: float = 10


class ReposicionIn(BaseModel):
    unidades: int = 0
    wip: int = 0


class CompraIn(BaseModel):
    proveedor: str
    detalle: str
    monto: float


class EstadoIn(BaseModel):
    estado: int


# ---------- Público (lo que ve el cliente) ----------
@app.get("/api/salud")
def salud():
    return {"ok": True, "hora_lima": hora_real_lima().strftime("%d/%m/%Y %H:%M:%S"), "estados": ESTADOS}


@app.get("/api/productos")
def productos():
    return motor.productos_publicos()


@app.post("/api/pedidos")
def crear_pedido(p: PedidoIn):
    return correr(motor.crear_pedido, p.model_dump() if hasattr(p, "model_dump") else p.dict())


@app.get("/api/pedidos/{clave}")
def consultar(clave: str):
    return motor.consultar(clave)


# ---------- Interno (requiere X-Admin-Key) ----------
@app.get("/api/admin/resumen", dependencies=[Depends(admin)])
def resumen():
    return motor.resumen_interno()


@app.patch("/api/admin/pedidos/{codigo}/estado", dependencies=[Depends(admin)])
def estado(codigo: str, e: EstadoIn):
    correr(motor.cambiar_estado, codigo, e.estado)
    return {"ok": True}


@app.post("/api/admin/pedidos/{codigo}/comprobante", dependencies=[Depends(admin)])
def comprobante(codigo: str):
    correr(motor.emitir_comprobante, codigo)
    return {"ok": True}


@app.post("/api/admin/pedidos/{codigo}/devolucion", dependencies=[Depends(admin)])
def devolucion(codigo: str):
    correr(motor.devolver, codigo)
    return {"ok": True}


@app.post("/api/admin/clientes", dependencies=[Depends(admin)])
def cliente(c: ClienteIn):
    correr(motor.agregar_cliente, c.model_dump() if hasattr(c, "model_dump") else c.dict())
    return {"ok": True}


@app.post("/api/admin/productos", dependencies=[Depends(admin)])
def producto(p: ProductoIn):
    correr(motor.agregar_producto, p.model_dump() if hasattr(p, "model_dump") else p.dict())
    return {"ok": True}


@app.post("/api/admin/productos/{pid}/reponer", dependencies=[Depends(admin)])
def reponer(pid: str, r: ReposicionIn):
    correr(motor.reponer_producto, pid, r.unidades, r.wip)
    return {"ok": True}


@app.delete("/api/admin/productos/{pid}", dependencies=[Depends(admin)])
def quitar(pid: str):
    motor.quitar_producto(pid)
    return {"ok": True}


@app.post("/api/admin/compras", dependencies=[Depends(admin)])
def compra(c: CompraIn):
    correr(motor.agregar_compra, c.model_dump() if hasattr(c, "model_dump") else c.dict())
    return {"ok": True}


@app.post("/api/admin/oc/{oc_id}/recibir", dependencies=[Depends(admin)])
def recibir(oc_id: int):
    correr(motor.recibir_oc, oc_id)
    return {"ok": True}


# ---------- Panel de producción (se abre en el navegador o en Simple Browser de VS Code) ----------
PANEL = r'''<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agua Loa | Panel de producción</title>
<style>
:root{--mar:#0b3954;--agua:#1f8a9e;--esp:#e9f3f1;--tapa:#f2b632;--ink:#13232d;--mut:#5d7078;--line:#cfe0dd;--bad:#b3372b;--ok:#1b7f4d}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,"Segoe UI",sans-serif;background:var(--esp);color:var(--ink)}
header{background:var(--mar);color:#fff;padding:12px 18px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
h1{margin:0;font:700 1.25rem Georgia,serif}h2{font:700 1.1rem Georgia,serif;margin:22px 0 8px}
main{max-width:1100px;margin:auto;padding:0 16px 40px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:12px}
.kp{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-top:14px}.kp div{background:#fff;border:1px solid var(--line);border-radius:12px;padding:10px}.kp b{display:block;font:700 1.35rem Georgia,serif;color:var(--agua)}
input,select{padding:8px;border:1px solid #aac6c3;border-radius:8px;font:inherit}
button{border:0;border-radius:8px;padding:8px 14px;font:600 .9rem system-ui;background:var(--tapa);color:var(--ink);cursor:pointer}button.g{background:#e3eeec}
.pipe{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}.st{padding:6px 10px;border-radius:8px;background:#e3eeec;color:var(--mut);font-size:.8rem}.st small{display:block}.st.ok{background:var(--ok);color:#fff}.st.now{background:var(--tapa);color:var(--ink);font-weight:700}.wait{padding:6px 10px;border-radius:8px;background:#fbe6e3;color:var(--bad);font-size:.8rem}
table{border-collapse:collapse;width:100%;font-size:.88rem}th,td{text-align:left;padding:6px;border-bottom:1px solid var(--line)}th{color:var(--mut)}
.sc{overflow-x:auto}.msg{color:var(--bad);font-weight:600}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:end}label{font-size:.8rem;font-weight:600;display:block}.mut{color:var(--mut)}[hidden]{display:none!important}
</style></head><body>
<header><h1>Agua Loa: panel de producción</h1><div id="rel">Conectando...</div></header>
<main>
<div class="card row" id="acc"><label>Clave de administrador<br><input id="k" type="password"></label><button id="en">Entrar</button><span class="msg" id="er"></span></div>
<div id="app" hidden>
<div class="kp" id="kp"></div>
<h2>Proceso de cada pedido (E1 a E7)</h2><div id="peds"></div>
<h2>Crear un pedido de prueba</h2>
<div class="card row"><label>Nombre<br><input id="t-n" value="Cliente de prueba"></label><label>DNI<br><input id="t-d" value="12345678" size="10"></label><label>Paquetes de botella (15 u.)<br><input id="t-b" type="number" min="0" value="2" style="width:90px"></label><label>Bidones 20 L<br><input id="t-l" type="number" min="0" value="1" style="width:90px"></label><button data-a="test">Crear pedido</button><span class="msg" id="t-m"></span></div>
<h2>Inventario</h2><div class="card sc" id="inv"></div>
<h2>Órdenes de compra por faltantes</h2><div class="card sc" id="oc"></div>
</div></main>
<script>
const $=id=>document.getElementById(id),esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])),M=n=>"S/ "+Number(n).toFixed(2);
const ES=["Pendiente","En preparación","En ruta de reparto","Entregado"];
let K=sessionStorage.getItem("k")||"";
async function api(p,o){o=o||{};const r=await fetch(p,Object.assign({},o,{headers:{"Content-Type":"application/json","X-Admin-Key":K}}));const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(typeof j.detail==="string"?j.detail:"Error "+r.status);return j}
const fd=s=>{const m=s.match(/(\d+)\/(\d+)\/(\d+) (\d+):(\d+)/);return new Date(m[3],m[2]-1,m[1],m[4],m[5])};
const tabla=(h,f)=>f.length?"<table><tr>"+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+f.join("")+"</table>":'<p class="mut">Sin registros todavía.</p>';
function pipe(o){const el=(Date.now()-fd(o.creado))/60000,off=Math.max(0,...o.faltantes.map(x=>x.lead_min));let acc=off;
  return o.programacion.map(e=>{const a=acc;acc+=e.min;const s=o.estado===3||el>=acc?"ok":el>=a?"now":"";return '<span class="st '+s+'"><b>'+esc(e.estacion.slice(0,2))+"</b> "+esc(e.estacion.slice(3))+"<small>"+e.min+" min</small></span>"}).join("")+(off?'<span class="wait">Espera de insumos: '+off+" min</span>":"")}
function draw(r){const f=r.finanzas;
  $("kp").innerHTML=[["Pedidos",r.pedidos.length],["En curso",r.pedidos.filter(o=>o.estado<3).length],["Ventas con comprobante",M(f.ventas)],["Compras",M(f.compras)],["Utilidad estimada",M(f.utilidad_estimada)]].map(a=>"<div><small>"+a[0]+"</small><b>"+a[1]+"</b></div>").join("");
  $("peds").innerHTML=r.pedidos.length?r.pedidos.map(o=>'<div class="card"><b>'+o.codigo+"</b> "+esc(o.nombre)+' <span class="mut">'+esc(o.creado)+", entrega estimada "+esc(o.entrega_estimada)+"</span><br>"+o.items.map(i=>i.q+" × "+esc(i.n)).join(" + ")+" | Total "+M(o.total)+" | Costo "+M(o.costo)+" | Margen neto "+M(o.margen)+'<div class="pipe">'+pipe(o)+"</div>"+o.faltantes.map(x=>'<div class="msg">Faltante: '+esc(x.insumo)+" ("+x.faltan+") &rarr; "+x.oc+", llega en "+x.lead_min+" min</div>").join("")+'<div class="row" style="margin-top:8px"><select data-s="'+o.codigo+'">'+ES.map((x,i)=>'<option value="'+i+'"'+(i===o.estado?" selected":"")+">"+x+"</option>").join("")+"</select>"+(o.comprobante?'<span class="mut">'+o.comprobante.tipo+" "+o.comprobante.serie+(o.devuelto?" (devuelto)":"")+"</span>":'<button class="g" data-a="emit" data-k="'+o.codigo+'">Emitir comprobante</button>')+"</div></div>").join(""):'<p class="mut">Aún no hay pedidos. Crea uno de prueba aquí abajo.</p>';
  $("inv").innerHTML=tabla(["Producto","PT (unid.)","WIP (unid.)","Para vender"],r.productos.map(p=>"<tr><td>"+esc(p.nombre)+"</td><td>"+p.stock_pt+"</td><td>"+p.wip+"</td><td>"+Math.floor((p.stock_pt+p.wip)/p.unidades_paquete)+"</td></tr>"))+tabla(["Materia prima","Stock","Proveedor","Entrega"],r.insumos.map(i=>"<tr><td>"+esc(i.nombre)+"</td><td>"+Number(i.stock).toFixed(1)+" "+esc(i.unidad)+"</td><td>"+esc(i.proveedor)+"</td><td>"+i.lead_min+" min</td></tr>"));
  $("oc").innerHTML=tabla(["Código","Insumo","Cantidad","Proveedor","Estado",""],r.oc.map(o=>"<tr><td>"+o.codigo+"</td><td>"+esc(o.insumo)+"</td><td>"+o.cantidad+"</td><td>"+esc(o.proveedor)+"</td><td>"+o.estado+"</td><td>"+(o.estado==="Pendiente"?'<button class="g" data-a="rec" data-k="'+o.id+'">Marcar recibida</button>':"")+"</td></tr>"))}
async function refresh(){if(!K)return;try{const r=await api("/api/admin/resumen");$("er").textContent="";$("acc").hidden=true;$("app").hidden=false;draw(r)}catch(e){$("er").textContent=e.message;$("app").hidden=true;$("acc").hidden=false;sessionStorage.removeItem("k");K=""}}
async function reloj(){try{const s=await (await fetch("/api/salud")).json();$("rel").textContent="Hora de Lima: "+s.hora_lima}catch(e){$("rel").textContent="Sin conexión con la API"}}
$("en").onclick=()=>{K=$("k").value;sessionStorage.setItem("k",K);refresh()};
$("k").addEventListener("keydown",e=>{if(e.key==="Enter")$("en").click()});
document.addEventListener("change",async e=>{const c=e.target.dataset.s;if(c){try{await api("/api/admin/pedidos/"+c+"/estado",{method:"PATCH",body:JSON.stringify({estado:+e.target.value})})}catch(x){alert(x.message)}refresh()}});
document.addEventListener("click",async e=>{const b=e.target.closest("[data-a]");if(!b)return;const a=b.dataset.a,k=b.dataset.k;
  try{if(a==="emit")await api("/api/admin/pedidos/"+k+"/comprobante",{method:"POST"});
  if(a==="rec")await api("/api/admin/oc/"+k+"/recibir",{method:"POST"});
  if(a==="test"){const items=[],pb=+$("t-b").value||0,pl=+$("t-l").value||0;if(pb)items.push({producto_id:"b",cantidad:pb});if(pl)items.push({producto_id:"d",cantidad:pl});
    const d=new Date();d.setMinutes(d.getMinutes()-d.getTimezoneOffset());
    const r=await api("/api/pedidos",{method:"POST",body:JSON.stringify({doc:$("t-d").value.trim(),nombre:$("t-n").value.trim(),telefono:"987654321",distrito:"Lima Cercado",direccion:"Av. Prueba 123",fecha_entrega:d.toISOString().slice(0,10),items:items})});
    $("t-m").style.color="#1b7f4d";$("t-m").textContent="Pedido "+r.codigo+" creado. Entrega estimada: "+r.entrega_estimada}}
  catch(x){$("t-m").style.color="";$("t-m").textContent=x.message}
  refresh()});
reloj();setInterval(reloj,10000);setInterval(refresh,5000);refresh();
</script></body></html>
'''


@app.get("/", include_in_schema=False)
def inicio():
    return RedirectResponse("/produccion")


@app.get("/produccion", response_class=HTMLResponse, include_in_schema=False)
def panel_produccion():
    return PANEL
