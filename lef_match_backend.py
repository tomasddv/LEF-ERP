"""LEF Match: isolated client demo. Uses only LEF_MATCH_DATABASE_URL.
The existing ERP DATABASE_URL is never read by this module.
"""
from __future__ import annotations
import os, re, secrets, hmac, json, gzip, math
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse
from fastapi import APIRouter, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.encoders import jsonable_encoder

router=APIRouter(prefix="/match")
ROOT=Path(__file__).resolve().parent
SCHEMA="lef_match_demo"
CATALOG=None
CATALOG_VERSION=None
def conf():
    dsn=os.getenv("LEF_MATCH_DATABASE_URL","")
    expected=os.getenv("LEF_MATCH_DB_HOST","")
    password=os.getenv("LEF_MATCH_PASSWORD","")
    if not dsn or not expected or urlparse(dsn).hostname!=expected or dsn==os.getenv("DATABASE_URL") or len(password)<12:
        raise HTTPException(503,"La demostración aún no está configurada.")
    return dsn,password
def connect():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(conf()[0],row_factory=dict_row,connect_timeout=8)
def auth(r,admin=False):
    conf()
    if not r.session.get("match_auth") or (admin and not r.session.get("match_admin")):
        raise HTTPException(401,"Ingresá a LEF Match.")
def csrf(r,token):
    if not token or not hmac.compare_digest(str(token),str(r.session.get("match_csrf",""))):
        raise HTTPException(403,"Sesión vencida. Volvé a ingresar.")
def result(data,status_code=200):
    raw=json.dumps(jsonable_encoder(data),ensure_ascii=False,separators=(",",":")).encode()
    if len(raw)>100000:
        return Response(gzip.compress(raw,compresslevel=3),status_code=status_code,media_type="application/json",headers={"Content-Encoding":"gzip","Cache-Control":"no-store"})
    return Response(raw,status_code=status_code,media_type="application/json",headers={"Cache-Control":"no-store"})
def ensure(c):
    c.execute("CREATE TABLE IF NOT EXISTS lef_match_demo.ui_meta (id int PRIMARY KEY CHECK(id=1), state jsonb NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS lef_match_demo.catalog_cache (id int PRIMARY KEY CHECK(id=1), data bytea NOT NULL)")
    c.execute("INSERT INTO lef_match_demo.ui_meta VALUES(1,%s::jsonb) ON CONFLICT DO NOTHING",(json.dumps({"groups":[],"rejected":[],"next":3}),))
    c.execute("CREATE TABLE IF NOT EXISTS lef_match_demo.catalog_sku (ref_id text PRIMARY KEY, sku text NOT NULL REFERENCES lef_match_demo.sku)")
    c.execute("CREATE INDEX IF NOT EXISTS catalog_sku_sku_idx ON lef_match_demo.catalog_sku(sku)")
    c.execute("CREATE TABLE IF NOT EXISTS lef_match_demo.sku_alias (old_sku text PRIMARY KEY REFERENCES lef_match_demo.sku, new_sku text NOT NULL REFERENCES lef_match_demo.sku)")
    c.execute("CREATE TABLE IF NOT EXISTS lef_match_demo.stock_marca (sku text NOT NULL REFERENCES lef_match_demo.sku, marca_key text NOT NULL, cantidad integer NOT NULL CHECK(cantidad>=0), PRIMARY KEY(sku,marca_key))")
    c.execute("CREATE TABLE IF NOT EXISTS lef_match_demo.presupuesto_marca (presupuesto_id bigint NOT NULL REFERENCES lef_match_demo.presupuesto, sku text NOT NULL REFERENCES lef_match_demo.sku, marca_key text NOT NULL, marca_label text NOT NULL, cantidad integer NOT NULL CHECK(cantidad>0), PRIMARY KEY(presupuesto_id,sku,marca_key))")
    # Two explicitly fictitious SKUs in the dedicated branch. Idempotent.
    c.execute("INSERT INTO lef_match_demo.sku(sku,descripcion,stock,minimo,costo,precio) VALUES ('LEF-M-00001','Conector 2 vías · EJEMPLO FICTICIO',5,3,2200,3500),('LEF-M-00002','Ficha 1 vía · EJEMPLO FICTICIO',2,4,1500,2800) ON CONFLICT DO NOTHING")
def meta(c,lock=False):
    return c.execute("SELECT state FROM lef_match_demo.ui_meta WHERE id=1"+(" FOR UPDATE" if lock else "")).fetchone()["state"]
def save_meta(c,m):
    c.execute("UPDATE lef_match_demo.ui_meta SET state=%s::jsonb WHERE id=1",(json.dumps(m,ensure_ascii=False),))
def fetch_catalog(c):
    global CATALOG,CATALOG_VERSION
    version=c.execute("SELECT xmin::text AS version FROM lef_match_demo.catalog_cache WHERE id=1").fetchone()
    if version and (CATALOG is None or CATALOG_VERSION!=version["version"]):
        q=c.execute("SELECT xmin::text AS version,data FROM lef_match_demo.catalog_cache WHERE id=1").fetchone()
        CATALOG=json.loads(gzip.decompress(bytes(q["data"])))
        CATALOG_VERSION=q["version"]
    return CATALOG or {"rows":[],"pairs":[],"links":[],"conflicts":[],"sources":[]}
def out_state(c):
    m=meta(c)
    inv={}
    for s in c.execute("SELECT * FROM lef_match_demo.sku ORDER BY sku").fetchall():
        inv[s["sku"]]={"sku":s["sku"],"name":s["descripcion"],"stock":s["stock"],"min":s["minimo"],"cost":float(s["costo"]) or None,"price":float(s["precio"]) or None,"active":s["activo"],"demo":s["sku"] in {"LEF-M-00001","LEF-M-00002"}}
    quotes=[]
    for q in c.execute("SELECT * FROM lef_match_demo.presupuesto ORDER BY id").fetchall():
        lines=c.execute("""SELECT l.sku,COALESCE(v.cantidad,l.cantidad) cantidad,l.precio_unit,s.descripcion,v.marca_key,v.marca_label
          FROM lef_match_demo.presupuesto_linea l JOIN lef_match_demo.sku s USING(sku)
          LEFT JOIN lef_match_demo.presupuesto_marca v ON v.presupuesto_id=l.presupuesto_id AND v.sku=l.sku
          WHERE l.presupuesto_id=%s ORDER BY l.sku,v.marca_key""",(q["id"],)).fetchall()
        quotes.append({"ref":q["referencia"],"customer":q["cliente"],"status":q["estado"],"at":q["creado"].isoformat(),"lines":[{"sku":l["sku"],"name":l["descripcion"],"qty":l["cantidad"],"price":float(l["precio_unit"]),"brandKey":l["marca_key"] or "","brandLabel":l["marca_label"] or ""} for l in lines]})
    sales=[]
    for s in c.execute("""SELECT p.referencia,v.fecha, sum(l.cantidad*l.precio_unit) total,sum(l.cantidad*l.costo_unit) costo
        FROM lef_match_demo.venta v JOIN lef_match_demo.presupuesto p ON p.id=v.presupuesto_id JOIN lef_match_demo.venta_linea l ON l.venta_id=v.id GROUP BY v.id,p.referencia,v.fecha ORDER BY v.fecha""").fetchall():
        sales.append({"ref":s["referencia"],"at":s["fecha"].isoformat(),"total":float(s["total"]),"cost":float(s["costo"]),"margin":float(s["total"]-s["costo"])})
    mapping={r["ref_id"]:r["sku"] for r in c.execute("SELECT ref_id,sku FROM lef_match_demo.catalog_sku")}
    aliases={r["old_sku"]:r["new_sku"] for r in c.execute("SELECT old_sku,new_sku FROM lef_match_demo.sku_alias")}
    stock_by_brand={}
    for r in c.execute("SELECT sku,marca_key,cantidad FROM lef_match_demo.stock_marca"):
        stock_by_brand.setdefault(r["sku"],{})[r["marca_key"]]=r["cantidad"]
    return {"stockByBrand":stock_by_brand,"skuByRef":mapping,"skuAliases":aliases,"groups":m["groups"],"rejected":m["rejected"],"next":m["next"],"inventory":inv,"quotes":quotes,"sales":sales,"importRows":[],"importPairs":[],"movs":[]}
def integer(v,minval=0,maxval=1000000):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or int(v)!=v or not minval<=v<=maxval:raise ValueError("Cantidad inválida.")
    return int(v)
def money(v):
    if isinstance(v,bool) or v is None:raise ValueError("Importe inválido.")
    try:d=Decimal(str(v))
    except (InvalidOperation,ValueError):raise ValueError("Importe inválido.")
    if not d.is_finite() or d<0 or d>999999999999:raise ValueError("Importe inválido.")
    return d.quantize(Decimal("0.01"))
def conflict(a,b):
    x,y=a.get("features",{}),b.get("features",{})
    return any(x.get(k) and y.get(k) and x[k]!=y[k] for k in ("vias","gender","voltage","amps","dims"))
def find_group(m,id):
    return next((g for g in m["groups"] if id in g["members"]),None)
def refkey(r):
    return (r["supplier"],r["brand"],r["code"])
def catalog_components(cat,groups):
    by={r["id"]:r for r in cat["rows"]}
    parents={i:i for i in by}
    def root(i):
        while parents[i]!=i:
            parents[i]=parents[parents[i]];i=parents[i]
        return i
    def union(a,b):
        if a in by and b in by:
            ra,rb=root(a),root(b)
            if ra!=rb:parents[rb]=ra
    unique={}
    for r in by.values():
        k=refkey(r)
        if k in unique:
            prev=by[unique[k]]
            if prev["description"]!=r["description"] or prev.get("price")!=r.get("price") or conflict(prev,r):
                raise ValueError("Un código de proveedor tiene variantes incompatibles; revisalo antes de cargar.")
            union(prev["id"],r["id"])
        else:unique[k]=r["id"]
    for l in cat["links"]:
        a,b=by[l["a"]],by[l["b"]]
        if a["brand"].casefold()!=b["brand"].casefold() or a["code"]!=b["code"] or conflict(a,b):continue
        union(a["id"],b["id"])
    for g in groups:
        ids=g["members"]
        if any(i not in by for i in ids):raise ValueError("Referencia de un SKU existente ausente.")
        for i in ids[1:]:union(ids[0],i)
    components={}
    for i in by:components.setdefault(root(i),[]).append(by[i])
    return list(components.values())

def seed_all(c,cat,m):
    components=catalog_components(cat,m["groups"])
    if not components:raise ValueError("No hay catálogo cargado.")
    existing={tuple(r[k] for k in ("proveedor","marca","codigo")):r["sku"] for r in c.execute("SELECT proveedor,marca,codigo,sku FROM lef_match_demo.referencia")}
    prior={r["ref_id"]:r["sku"] for r in c.execute("SELECT ref_id,sku FROM lef_match_demo.catalog_sku")}
    sku_rows=[];ref_rows=[];map_rows=[]; seen=set(); n=int(m["next"])
    for comp in components:
        owned={existing[refkey(r)] for r in comp if refkey(r) in existing}|{prior[r["id"]] for r in comp if r["id"] in prior}
        if len(owned)>1:raise ValueError("Hay componentes con dos SKU existentes. No se fusionó inventario.")
        if owned:sku=next(iter(owned))
        else:
            if n>9999999:raise ValueError("Límite de numeración.")
            sku=f"LEF-M-{n:05d}";n+=1
            representative=next((r for r in comp if r["type"]=="catalogo"),comp[0])
            sku_rows.append((sku,representative["description"][:450]))
        for r in comp:
            k=refkey(r)
            if k not in seen and k not in existing:
                ref_rows.append((sku,*k,r.get("price"),r.get("source")));seen.add(k)
            if r["id"] not in prior:map_rows.append((r["id"],sku))
    # COPY via staging tables: no one-query-per-product, all-or-nothing transaction.
    c.execute("CREATE TEMP TABLE bulk_sku(sku text, descripcion text) ON COMMIT DROP")
    c.execute("CREATE TEMP TABLE bulk_ref(sku text,proveedor text,marca text,codigo text,precio_lista numeric,fuente text) ON COMMIT DROP")
    c.execute("CREATE TEMP TABLE bulk_map(ref_id text,sku text) ON COMMIT DROP")
    with c.cursor() as cur:
        for name,records in (("bulk_sku",sku_rows),("bulk_ref",ref_rows),("bulk_map",map_rows)):
            with cur.copy("COPY "+name+" FROM STDIN") as cp:
                for row in records:cp.write_row(row)
    c.execute("INSERT INTO lef_match_demo.sku(sku,descripcion) SELECT sku,descripcion FROM bulk_sku")
    c.execute("INSERT INTO lef_match_demo.referencia(sku,proveedor,marca,codigo,precio_lista,fuente) SELECT sku,proveedor,marca,codigo,precio_lista,fuente FROM bulk_ref")
    c.execute("INSERT INTO lef_match_demo.catalog_sku(ref_id,sku) SELECT ref_id,sku FROM bulk_map")
    m["next"]=n; m["catalogSkuSeeded"]=True
    save_meta(c,m)
    return len(components),len(sku_rows),len(ref_rows)

def link_seeded(c,m,cat,ids,confirmed):
    if not confirmed:raise ValueError("Confirmá que verificaste las referencias.")
    if not isinstance(ids,list) or not 1<=len(ids)<=2:raise ValueError("Seleccioná uno o dos repuestos.")
    by={r["id"]:r for r in cat["rows"]};canon={l["b"]:l["a"] for l in cat["links"]}
    ids=list(dict.fromkeys(canon.get(i,i) for i in ids if isinstance(i,str)))
    if not ids or any(i not in by for i in ids):raise ValueError("Referencia no encontrada.")
    groups=[find_group(m,i) for i in ids]
    gs={g["id"]:g for g in groups if g}
    if len(gs)>1:raise ValueError("No se pueden unir dos equivalencias confirmadas.")
    g=next(iter(gs.values()),None)
    allids=list(dict.fromkeys((g["members"] if g else [])+ids))
    if any(conflict(by[a],by[b]) for n,a in enumerate(allids) for b in allids[n+1:]):raise ValueError("Hay características incompatibles.")
    current={r["ref_id"]:r["sku"] for r in c.execute("SELECT ref_id,sku FROM lef_match_demo.catalog_sku WHERE ref_id=ANY(%s)",(allids,))}
    if len(current)!=len(allids):raise ValueError("Falta asignar un SKU del catálogo.")
    sku=g["id"] if g else current[ids[0]]
    if len(ids)==1:return sku
    for other in set(current.values())-{sku}:
        old=c.execute("SELECT stock,minimo,costo,precio,activo FROM lef_match_demo.sku WHERE sku=%s FOR UPDATE",(other,)).fetchone()
        history=c.execute("SELECT 1 FROM lef_match_demo.presupuesto_linea WHERE sku=%s UNION ALL SELECT 1 FROM lef_match_demo.stock_mov WHERE sku=%s LIMIT 1",(other,other)).fetchone()
        if not old or not old["activo"] or any(old[k] for k in ("stock","minimo","costo","precio")) or history:
            raise ValueError("La otra referencia tiene stock, precios o movimientos. Revisá antes de unificar.")
        c.execute("UPDATE lef_match_demo.referencia SET sku=%s WHERE sku=%s",(sku,other))
        c.execute("UPDATE lef_match_demo.catalog_sku SET sku=%s WHERE sku=%s",(sku,other))
        c.execute("UPDATE lef_match_demo.sku_alias SET new_sku=%s WHERE new_sku=%s",(sku,other))
        c.execute("INSERT INTO lef_match_demo.sku_alias VALUES(%s,%s)",(other,sku))
        c.execute("UPDATE lef_match_demo.sku SET activo=false WHERE sku=%s",(other,))
    if not g:
        g={"id":sku,"name":by[ids[0]]["description"][:450],"members":[],"confirmedAt":datetime.now(timezone.utc).isoformat()}
        m["groups"].append(g)
    g["members"]=allids
    return sku

def link(c,m,cat,ids,confirmed):
    if m.get("catalogSkuSeeded"):return link_seeded(c,m,cat,ids,confirmed)
    if not confirmed:raise ValueError("Confirmá que verificaste las referencias.")
    if not isinstance(ids,list) or not 1<=len(ids)<=2:raise ValueError("Seleccioná uno o dos repuestos.")
    by={r["id"]:r for r in cat["rows"]};canonical={l["b"]:l["a"] for l in cat["links"]}
    ids=list(dict.fromkeys(canonical.get(i,i) for i in ids if isinstance(i,str)))
    if not ids or any(i not in by for i in ids):raise ValueError("Referencia no encontrada.")
    old=[find_group(m,i) for i in ids];gs={g["id"]:g for g in old if g}
    if len(gs)>1:raise ValueError("No se pueden unir dos SKUs ya creados.")
    g=next(iter(gs.values()),None);allids=list(dict.fromkeys((g["members"] if g else [])+ids))
    if any(conflict(by[a],by[b]) for n,a in enumerate(allids) for b in allids[n+1:]):raise ValueError("Hay características incompatibles.")
    if not g:
        n=integer(m["next"],3,9999999);sku=f"LEF-M-{n:05d}";m["next"]+=1
        g={"id":sku,"name":by[ids[0]]["description"][:450],"members":[],"confirmedAt":datetime.now(timezone.utc).isoformat()}
        c.execute("INSERT INTO lef_match_demo.sku(sku,descripcion) VALUES(%s,%s)",(sku,g["name"]))
        m["groups"].append(g)
    for i in allids:
        r=by[i]
        c.execute("""INSERT INTO lef_match_demo.referencia(sku,proveedor,marca,codigo,precio_lista,fuente) VALUES(%s,%s,%s,%s,%s,%s)
         ON CONFLICT(proveedor,marca,codigo) DO UPDATE SET precio_lista=EXCLUDED.precio_lista WHERE lef_match_demo.referencia.sku=EXCLUDED.sku""",
         (g["id"],r["supplier"],r["brand"],r["code"],r.get("price"),r.get("source")))
        actual=c.execute("SELECT sku FROM lef_match_demo.referencia WHERE proveedor=%s AND marca=%s AND codigo=%s",(r["supplier"],r["brand"],r["code"])).fetchone()
        if actual["sku"]!=g["id"]:raise ValueError("Referencia ya vinculada a otro SKU.")
    g["members"]=allids
    return g["id"]
def sku_brands(c,sku):
    # A brand is a physical variant; two suppliers of the same brand are not two stock piles.
    return {x["marca"].strip().lower():x["marca"].strip() for x in c.execute("SELECT DISTINCT marca FROM lef_match_demo.referencia WHERE sku=%s ORDER BY marca",(sku,))}

def variant_rows(c,sku):
    return {r["marca_key"]:r["cantidad"] for r in c.execute("SELECT marca_key,cantidad FROM lef_match_demo.stock_marca WHERE sku=%s",(sku,))}

def variant_stock_edit(c,a):
    sku=a.get("sku"); brands=sku_brands(c,sku)
    if not brands:raise ValueError("Este SKU no tiene marca de catálogo.")
    old=c.execute("SELECT stock FROM lef_match_demo.sku WHERE sku=%s AND activo FOR UPDATE",(sku,)).fetchone()
    if not old:raise ValueError("SKU no encontrado.")
    items=a.get("items")
    if not isinstance(items,list) or len(items)!=len(brands):raise ValueError("Completá todas las marcas.")
    values={}
    for x in items:
        if not isinstance(x,dict):raise ValueError("Marca inválida.")
        k=x.get("brandKey")
        if k not in brands or k in values:raise ValueError("Marca inválida o repetida.")
        values[k]=integer(x.get("qty"))
    unallocated=integer(a.get("unallocated",0))
    total=sum(values.values())+unallocated
    if total>1000000:raise ValueError("Stock total demasiado grande.")
    for k,n in values.items():
        c.execute("INSERT INTO lef_match_demo.stock_marca VALUES(%s,%s,%s) ON CONFLICT(sku,marca_key) DO UPDATE SET cantidad=EXCLUDED.cantidad",(sku,k,n))
    c.execute("UPDATE lef_match_demo.sku SET stock=%s WHERE sku=%s",(total,sku))
    if total!=old["stock"]:c.execute("INSERT INTO lef_match_demo.stock_mov(sku,delta,motivo) VALUES(%s,%s,'AJUSTE POR MARCA DEMO')",(sku,total-old["stock"]))

def sale_brand_plan(total,brands,allocated,charges):
    """Return explicit brand decrements, protecting common stock and unknown allocation."""
    if sum(allocated.values())>total:raise ValueError("Stock por marca supera el total; revisalo.")
    remaining=dict(allocated);unassigned=total-sum(remaining.values());decrements={}
    for brand,qty in charges:
        if brand:
            if brand not in brands:raise ValueError("Marca no disponible para ese SKU.")
            available=remaining.get(brand,0)
            # One real brand only: historic total belongs to that sole known brand.
            if len(brands)==1:
                if qty>available+unassigned:raise ValueError("Stock insuficiente de esa marca.")
                assigned=min(available,qty);unassigned-=qty-assigned
            else:
                if qty>available:raise ValueError("Stock insuficiente de esa marca.")
                assigned=qty
            remaining[brand]=available-assigned;decrements[brand]=decrements.get(brand,0)+assigned
        else:
            if qty>unassigned:raise ValueError("Stock sin clasificar insuficiente. Elegí una marca.")
            unassigned-=qty
    return decrements

def sale_with_brand(c,reference):
    p=c.execute("SELECT id,estado FROM lef_match_demo.presupuesto WHERE referencia=%s FOR UPDATE",(reference,)).fetchone()
    if not p:raise ValueError("Presupuesto inexistente.")
    if p["estado"]=="vendido":return c.execute("SELECT lef_match_demo.confirmar_venta(%s)",(p["id"],)).fetchone()
    # Same transaction and SKU-level locks as the existing atomic sale function.
    plan=[]
    lines=c.execute("SELECT sku,cantidad FROM lef_match_demo.presupuesto_linea WHERE presupuesto_id=%s ORDER BY sku",(p["id"],)).fetchall()
    for line in lines:
        sku=line["sku"]; st=c.execute("SELECT stock,activo FROM lef_match_demo.sku WHERE sku=%s FOR UPDATE",(sku,)).fetchone()
        if not st or not st["activo"]:raise ValueError("SKU inactivo.")
        brands=sku_brands(c,sku);allocated=variant_rows(c,sku)
        vs=c.execute("SELECT marca_key,cantidad FROM lef_match_demo.presupuesto_marca WHERE presupuesto_id=%s AND sku=%s ORDER BY marca_key",(p["id"],sku)).fetchall()
        charges=[(v["marca_key"],v["cantidad"]) for v in vs] if vs else [(next(iter(brands)) if len(brands)==1 else "",line["cantidad"])]
        if sum(n for _,n in charges)!=line["cantidad"]:raise ValueError("Las cantidades por marca no coinciden con el presupuesto.")
        for key,n in sale_brand_plan(st["stock"],brands,allocated,charges).items():
            if n:plan.append((n,sku,key))
    result=c.execute("SELECT lef_match_demo.confirmar_venta(%s)",(p["id"],)).fetchone()
    for n,sku,k in plan:c.execute("UPDATE lef_match_demo.stock_marca SET cantidad=cantidad-%s WHERE sku=%s AND marca_key=%s",(n,sku,k))
    return result

def command(c,a):
    m=meta(c,True);act=a.get("action")
    if act=="link":
        link(c,m,fetch_catalog(c),a.get("ids"),a.get("verified") is True)
    elif act in ("reject","restore"):
        key=a.get("key")
        if not isinstance(key,str) or len(key)>180:raise ValueError("Código inválido.")
        if act=="reject":
            cat=fetch_catalog(c)
            if not any("|".join(sorted([p["a"],p["b"]]))==key for p in cat["pairs"]):raise ValueError("Candidata inexistente.")
            if key not in m["rejected"]:m["rejected"].append(key)
        else:m["rejected"]=[x for x in m["rejected"] if x!=key]
    elif act=="unlink":
        if m.get("catalogSkuSeeded"):raise ValueError("El catálogo ya fue numerado. La separación requiere revisión de etiquetas y movimientos.")
        sku=a.get("sku");g=next((g for g in m["groups"] if g["id"]==sku),None)
        if not g:raise ValueError("SKU no encontrado.")
        s=c.execute("SELECT stock FROM lef_match_demo.sku WHERE sku=%s FOR UPDATE",(sku,)).fetchone()
        hist=c.execute("SELECT 1 FROM lef_match_demo.presupuesto_linea WHERE sku=%s UNION ALL SELECT 1 FROM lef_match_demo.stock_mov WHERE sku=%s LIMIT 1",(sku,sku)).fetchone()
        if s["stock"] or hist:raise ValueError("El SKU tiene movimientos o presupuestos. No se puede desvincular.")
        # Preserve SKU numbering; only release the references, after explicit user click.
        c.execute("DELETE FROM lef_match_demo.referencia WHERE sku=%s",(sku,))
        c.execute("UPDATE lef_match_demo.sku SET activo=false WHERE sku=%s",(sku,))
        m["groups"]=[x for x in m["groups"] if x["id"]!=sku]
    elif act=="stock_marca":
        variant_stock_edit(c,a)
    elif act=="stock":
        sku=a.get("sku");n=integer(a.get("stock"));mi=integer(a.get("min"));co=money(a.get("cost"));pr=money(a.get("price"))
        if co<=0 or pr<=0:raise ValueError("Ingresá un costo y precio mayores que cero.")
        s=c.execute("SELECT stock FROM lef_match_demo.sku WHERE sku=%s AND activo FOR UPDATE",(sku,)).fetchone()
        if not s:raise ValueError("SKU no encontrado.")
        allocated=sum(variant_rows(c,sku).values())
        if n<allocated:raise ValueError("El stock total no puede ser menor al stock por marca. Ajustá las cantidades por marca.")
        c.execute("UPDATE lef_match_demo.sku SET stock=%s,minimo=%s,costo=%s,precio=%s WHERE sku=%s",(n,mi,co,pr,sku))
        if n!=s["stock"]:c.execute("INSERT INTO lef_match_demo.stock_mov(sku,delta,motivo) VALUES(%s,%s,'AJUSTE DEMO')",(sku,n-s["stock"]))
    elif act=="quote":
        lines=a.get("lines")
        if not isinstance(lines,list) or not 1<=len(lines)<=100:raise ValueError("Presupuesto vacío o demasiado grande.")
        clean=[];seen=set();totals={}
        for l in lines:
            if not isinstance(l,dict):raise ValueError("Renglón inválido.")
            sku=l.get("sku");qty=integer(l.get("qty"),1,100000);p=money(l.get("price"))
            if p<=0:raise ValueError("Precio inválido.")
            if not c.execute("SELECT 1 FROM lef_match_demo.sku WHERE sku=%s AND activo AND precio>0",(sku,)).fetchone():raise ValueError("SKU no disponible.")
            brands=sku_brands(c,sku)
            brand=l.get("brandKey","")
            if not isinstance(brand,str):raise ValueError("Marca inválida.")
            if not brand and len(brands)==1:brand=next(iter(brands))
            if brand and brand not in brands:raise ValueError("Marca inválida.")
            label=brands.get(brand,"Sin clasificar" if brands else "")
            if (sku,brand) in seen:raise ValueError("SKU y marca repetidos.")
            seen.add((sku,brand))
            if sku in totals and totals[sku][1]!=p:raise ValueError("Usá el mismo precio unitario para las marcas de un SKU.")
            totals[sku]=(totals.get(sku,(0,p))[0]+qty,p)
            clean.append((sku,brand,label,qty))
        req=str(a.get("request_id",""))
        if not re.fullmatch(r"[a-zA-Z0-9-]{16,80}",req):raise ValueError("Referencia de solicitud inválida.")
        reference="P-"+req
        q=c.execute("SELECT id FROM lef_match_demo.presupuesto WHERE referencia=%s",(reference,)).fetchone()
        if not q:
            q=c.execute("INSERT INTO lef_match_demo.presupuesto(referencia,cliente) VALUES(%s,%s) RETURNING id",(reference,str(a.get("customer",""))[:120])).fetchone()
            for sku,(qty,p) in totals.items():c.execute("INSERT INTO lef_match_demo.presupuesto_linea(presupuesto_id,sku,cantidad,precio_unit) VALUES(%s,%s,%s,%s)",(q["id"],sku,qty,p))
            for sku,brand,label,qty in clean:c.execute("INSERT INTO lef_match_demo.presupuesto_marca VALUES(%s,%s,%s,%s,%s)",(q["id"],sku,brand,label,qty))
    elif act=="sale":
        sale_with_brand(c,a.get("ref"))
    else:raise ValueError("Acción no permitida.")
    save_meta(c,m)
    return out_state(c)
@router.get("/login")
def login_get(r:Request):
    conf();r.session["match_login_token"]=secrets.token_urlsafe(24)
    return HTMLResponse("""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>LEF Match</title><style>body{background:#f4f7f8;font:16px system-ui;color:#153750;display:grid;place-items:center;height:95vh}form{background:white;padding:32px;border-radius:16px;max-width:340px;box-shadow:0 8px 30px #1232}input,button{box-sizing:border-box;width:100%;padding:13px;border-radius:9px;border:1px solid #cbd9dd;margin-top:10px;font:inherit}button{background:#087b82;border:none;color:white;font-weight:bold}</style><form action="/match/login" method="post"><h1>LEF Match</h1><p>Acceso a demostración privada.</p><input name="password" type="password" required placeholder="Contraseña"><input name="token" type="hidden" value='"""+r.session["match_login_token"]+"""'><button>Ingresar</button></form>""",headers={"Cache-Control":"no-store"})
@router.post("/login")
def login_post(r:Request,password:str=Form(...),token:str=Form(...)):
    _,pw=conf()
    if not hmac.compare_digest(token,str(r.session.get("match_login_token",""))):raise HTTPException(403,"Sesión vencida.")
    apw=os.getenv("LEF_MATCH_ADMIN_PASSWORD","")
    admin=bool(apw and hmac.compare_digest(password,apw))
    if not admin and not hmac.compare_digest(password,pw):raise HTTPException(401,"Contraseña incorrecta.")
    r.session["match_auth"]=True;r.session["match_admin"]=admin;r.session["match_csrf"]=secrets.token_urlsafe(32)
    return RedirectResponse("/match/",303)
@router.get("/")
def index(r:Request):
    if not r.session.get("match_auth"):return RedirectResponse("/match/login",303)
    auth(r)
    page=(ROOT/"lef_match_index.html").read_text()
    return HTMLResponse(page.replace("__CSRF__",r.session["match_csrf"]),headers={"Cache-Control":"no-store"})
@router.get("/api/catalog")
def catalog(r:Request):
    auth(r)
    with connect() as c:
        ensure(c)
        q=c.execute("SELECT data FROM lef_match_demo.catalog_cache WHERE id=1").fetchone()
        if q:
            return Response(bytes(q["data"]),media_type="application/json",headers={"Content-Encoding":"gzip","Cache-Control":"no-store"})
        return result({"rows":[],"pairs":[],"links":[],"conflicts":[],"sources":[]})
@router.get("/api/state")
def state(r:Request):
    auth(r)
    with connect() as c:
        ensure(c)
        s=out_state(c);s["admin"]=bool(r.session.get("match_admin"))
        return result(s)
@router.post("/api/action")
async def action(r:Request):
    auth(r);csrf(r,r.headers.get("x-csrf-token"))
    try:
        a=await r.json()
        if not isinstance(a,dict) or len(json.dumps(a))>200000:raise ValueError("Solicitud inválida.")
        with connect() as c:
            ensure(c);s=command(c,a);s["admin"]=bool(r.session.get("match_admin"))
            return result(s)
    except ValueError as e:return result({"error":str(e)},400)
    except Exception as e:
        # Do not publish SQL details, DSNs or personal data.
        if "Stock insuficiente" in str(e):return result({"error":"Stock insuficiente o SKU inactivo."},409)
        return result({"error":"No se pudo guardar. Verificá la conexión y la disponibilidad."},409)
@router.get("/cargar-catalogo")
def upload_page(r:Request):
    auth(r,True)
    return HTMLResponse("<h1>Cargar catálogo privado de LEF Match</h1><p>Solo administrador. El archivo se guarda en Neon de prueba.</p><form method=post enctype=multipart/form-data><input type=file name=file accept=.json required><input type=hidden name=token value='"+r.session["match_csrf"]+"'><button>Cargar</button></form>",headers={"Cache-Control":"no-store"})
@router.post("/cargar-catalogo")
async def upload(r:Request,file:UploadFile=File(...),token:str=Form(...)):
    global CATALOG
    auth(r,True);csrf(r,token)
    raw=await file.read(20_000_001)
    if len(raw)>20_000_000:raise HTTPException(413,"Catálogo demasiado grande.")
    try:
        d=json.loads(raw)
        if not isinstance(d,dict) or not all(isinstance(d.get(k),list) for k in ("rows","pairs","links","conflicts","sources")) or not 1<=len(d["rows"])<=60000:raise ValueError()
        ids=set()
        for x in d["rows"]:
            if not isinstance(x,dict) or any(not isinstance(x.get(k),str) or len(x[k])>1000 for k in ("id","supplier","brand","code","description","source")) or x["id"] in ids:raise ValueError()
            ids.add(x["id"])
            im=x.get("image")
            if im and (len(im)>200000 or re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/=]+",im) is None):raise ValueError()
        for k in ("pairs","links","conflicts"):
            if any(x.get("a") not in ids or x.get("b") not in ids for x in d[k]):raise ValueError()
    except Exception as e:raise HTTPException(400,"Archivo de catálogo inválido.") from e
    with connect() as c:
        ensure(c)
        m=meta(c,True)
        if m["groups"] or m.get("catalogSkuSeeded"):raise HTTPException(409,"No reemplaces el catálogo después de confirmar SKUs.")
        c.execute("INSERT INTO lef_match_demo.catalog_cache VALUES (1,%s) ON CONFLICT(id) DO UPDATE SET data=EXCLUDED.data",(gzip.compress(raw),))
    CATALOG=d
    return RedirectResponse("/match/",303)
@router.get("/crear-skus")
def seed_page(r:Request):
    auth(r,True)
    return HTMLResponse("<h1>Asignar SKU a todo el catálogo de prueba</h1><p>Conserva los SKU existentes, los códigos y precios de proveedores. No carga stock ni precios comerciales de venta.</p><form method=post><input type=hidden name=token value='"+r.session["match_csrf"]+"'><button>Crear SKU para todos los repuestos</button></form>",headers={"Cache-Control":"no-store"})
@router.post("/crear-skus")
def seed_post(r:Request,token:str=Form(...)):
    auth(r,True);csrf(r,token)
    try:
        with connect() as c:
            ensure(c);m=meta(c,True);counts=seed_all(c,fetch_catalog(c),m)
    except ValueError as e:raise HTTPException(409,str(e))
    return HTMLResponse(f"<h1>Catálogo numerado</h1><p>{counts[0]} SKUs de catálogo; {counts[1]} nuevos; {counts[2]} referencias nuevas.</p><a href='/match/'>Abrir LEF Match</a>",headers={"Cache-Control":"no-store"})

@router.get("/qr/{sku}")
def qr(r:Request,sku:str):
    auth(r)
    if not re.fullmatch(r"LEF-M-[0-9]{5,}",sku):raise HTTPException(404,"SKU no encontrado.")
    with connect() as c:
        if not c.execute("SELECT 1 FROM lef_match_demo.sku WHERE sku=%s AND activo UNION ALL SELECT 1 FROM lef_match_demo.sku_alias WHERE old_sku=%s",(sku,sku)).fetchone():raise HTTPException(404,"SKU no encontrado.")
    from reportlab.graphics.barcode import qrencoder
    q=qrencoder.QRCode(None,qrencoder.QRErrorCorrectLevel.L);q.addData(sku);q.make()
    n=q.moduleCount+8
    path="".join(f"M{x+4} {y+4}h1v1h-1z" for y,row in enumerate(q.modules) for x,v in enumerate(row) if v)
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="white"/><path fill="black" d="{path}"/></svg>'
    return Response(svg,media_type="image/svg+xml",headers={"Cache-Control":"private, no-store"})

