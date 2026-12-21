"""LEF ERP • lightweight POS, stock, sourcing & purchasing portal.
For commercial workflows. Documents are INTERNAL; no ARCA/CAE integration.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime
from io import StringIO
from pathlib import Path
from decimal import Decimal
import csv
import json
import os
import re
import secrets
import tempfile
import time
import traceback
from urllib.parse import quote

from fastapi import FastAPI, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.exc import IntegrityError

import storage as db
from pricing import parse_money, suggested_price
from imports import parse_pdf,parse_sheet,suggest

ROOT=Path(__file__).resolve().parent
IS_PRODUCTION=os.getenv('APP_ENV')=='production' or os.getenv('RENDER')=='true'
PASSWORD=os.getenv('APP_PASSWORD','')
SECRET=os.getenv('SECRET_KEY','')
if IS_PRODUCTION and (not PASSWORD or len(PASSWORD)<10 or not SECRET or len(SECRET)<24 or not os.getenv('DATABASE_URL')):
    raise RuntimeError('Producción necesita APP_PASSWORD (10+ caracteres), SECRET_KEY (24+) y DATABASE_URL de PostgreSQL persistente.')
APP_SECRET=SECRET or secrets.token_hex(32)
app=FastAPI(title='LEF ERP',docs_url=None,redoc_url=None,openapi_url=None)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
from lef_match_backend import router as lef_match_router
app.include_router(lef_match_router)
templates=Jinja2Templates(directory=str(ROOT/'templates'))

NAV=[('dashboard','/','Resumen','◈'),('catalogo','/catalogo','Catálogo','▦'),
     ('proveedores','/proveedores','Proveedores','♧'),('comparador','/comparador','Comparador','⇄'),
     ('inventario','/inventario','Inventario','▤'),('ventas','/ventas','Ventas','◉'),
     ('reposicion','/reposicion','Reposición','↗'),('importar','/importar','Importar listas','⇧'),
     ('personalizacion','/personalizacion','Personalización','✦')]

if os.getenv('LEF_MATCH_DATABASE_URL'):
    NAV.insert(1,('match','/match/','LEF Match','⇄'))

def money(v):
    try:
        if v is None:return '—'
        return '$ '+f'{float(v):,.2f}'.replace(',','_').replace('.',',').replace('_','.')
    except (ValueError,TypeError):return '—'
def num(v):
    try:return f'{int(v):,}'.replace(',','.')
    except (ValueError,TypeError):return '—'
def datefmt(v):
    if isinstance(v,datetime):return v.strftime('%d/%m/%Y %H:%M')
    return str(v)[:16] if v else ''
templates.env.filters.update(money=money,num=num,datefmt=datefmt)

@app.on_event('startup')
def startup():db.init()

@app.middleware('http')
async def secure_middleware(request:Request,call_next):
    if request.url.path not in ('/login','/health','/match') and not request.url.path.startswith(('/static/','/match/')):
        if not request.session.get('auth'):
            return RedirectResponse('/login',status_code=303)
    if request.method=='POST':
        if request.headers.get('origin'):
            from urllib.parse import urlsplit
            origin=urlsplit(request.headers['origin']);host=request.headers.get('host','')
            if origin.netloc!=host:
                return Response('Origen no autorizado.',status_code=403)
    return await call_next(request)

def flash(request,txt,kind='ok'):
    request.session['flash']={'message':txt,'kind':kind}

def go(url):return RedirectResponse(url,status_code=303)

def render(request,name,**context):
    if 'csrf' not in request.session:request.session['csrf']=secrets.token_urlsafe(24)
    theme=db.get_appearance()
    payload=dict(request=request,csrf=request.session['csrf'],nav=NAV,theme=theme,theme_css=theme_style(theme),
        active=request.url.path.split('/')[1] or 'dashboard',
        flash=request.session.pop('flash',None),
        backend=('PostgreSQL' if db.IS_POSTGRES else 'SQLite local'),
        title='LEF')
    payload.update(context)
    return templates.TemplateResponse(request,name,payload)

async def verified_form(request:Request):
    form=await request.form()
    if not secrets.compare_digest(str(form.get('csrf','')),str(request.session.get('csrf',''))):
        from fastapi import HTTPException
        raise HTTPException(status_code=403,detail='Sesión vencida o token CSRF inválido.')
    return form

def n(value,default=0):
    value=parse_money(value)
    return float(value) if value is not None else default

def i(value,default=0):
    try:return int(value)
    except (ValueError,TypeError):return default

def fail(request,error,url):
    flash(request,str(error),'error')
    return go(url)


def _blend(one, two, mix):
    av=[int(one[j:j+2],16) for j in (1,3,5)]
    bv=[int(two[j:j+2],16) for j in (1,3,5)]
    return '#'+''.join(f'{round(a*(1-mix)+b*mix):02x}' for a,b in zip(av,bv))

def theme_style(theme):
    # Local and persisted values both pass through this strict whitelist.
    safe={}
    for name,default in db.THEME_DEFAULTS.items():
        value=str(theme.get(name,default))
        if name=='font_family':safe[name]=value if value in db.THEME_FONTS else default
        else:safe[name]=value if re.fullmatch(r'#[0-9a-fA-F]{6}',value) else default
    bg=safe['background']
    channels=[int(bg[i:i+2],16)/255 for i in (1,3,5)]
    lum=sum(weight*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
            for weight,v in zip((.2126,.7152,.0722),channels))
    light=lum>.27
    shades={
        '--bg':bg,
        '--side':_blend(bg,'#dbe5f0' if light else '#172e49',.23),
        '--panel':_blend(bg,'#ffffff' if light else '#344660',.15 if not light else .74),
        '--panel2':_blend(bg,'#ffffff' if light else '#384a65',.24 if not light else .57),
        '--field-bg':_blend(bg,'#ffffff' if light else '#152b43',.14 if not light else .74),
        '--border':_blend(bg,'#506681' if light else '#9eb2ce',.29),
        '--txt':safe['text_color'],
        '--muted':'#52677c' if light else '#9fb1c5',
        '--teal':safe['accent_color'],
        '--chart-primary':safe['chart_primary'],
        '--chart-secondary':safe['chart_secondary'],
        '--chart-tertiary':safe['chart_tertiary'],
        '--ui-font':"'"+safe['font_family']+"',sans-serif" if safe['font_family'] not in ('Georgia',) else 'Georgia,serif',
    }
    return ';'.join(f'{key}:{val}' for key,val in shades.items())

@app.get('/personalizacion')
def appearance_page(request:Request):
    return render(request,'personalizacion.html',fonts=sorted(db.THEME_FONTS))

@app.post('/personalizacion')
async def appearance_save(request:Request):
    f=await verified_form(request)
    try:
        db.save_appearance(f)
        flash(request,'Diseño LEF guardado. Se verá en todas las pantallas y se conserva en la base de datos.')
    except ValueError as err:
        flash(request,str(err),'error')
    return go('/personalizacion')

@app.get('/health')
def health():
    rss=0
    try:
        with open('/proc/self/status',encoding='utf8') as f:
            m=re.search(r'^VmRSS:\s+(\d+)\s+kB',f.read(),re.M)
            if m:rss=round(int(m.group(1))/1024,1)
    except OSError:pass
    return {'status':'ok','memory_rss_mb':rss}

@app.get('/login')
def login(request:Request):
    if request.session.get('auth'):return go('/')
    return render(request,'login.html')

@app.post('/login')
async def do_login(request:Request):
    f=await verified_form(request)
    import hmac
    if hmac.compare_digest(str(f.get('password','')),PASSWORD or 'demo123'):
        request.session.clear();request.session['auth']=True
        request.session['csrf']=secrets.token_urlsafe(24)
        return go('/')
    return fail(request,'Contraseña incorrecta.','/login')

@app.post('/logout')
async def logout(request:Request):
    await verified_form(request)
    request.session.clear();return go('/login')

@app.get('/')
def dashboard(request:Request):
    stats=db.dashboard()
    return render(request,'dashboard.html',stats=stats,charts=db.analytics_charts())

@app.get('/catalogo')
def catalogo(request:Request,q:str=''):
    prod=db.list_products(limit=350,q=q)
    quantities=db.stock_map()
    byp=defaultdict(list)
    for offer in db.get_offers():byp[offer['product_id']].append(offer)
    for p in prod:
        p['stock']=quantities.get(p['id'],0)
        valid=[o for o in byp[p['id']] if o['suggested'] is not None]
        p['price']=min((o['suggested'] for o in valid),default=None)
        p['offer_count']=len(byp[p['id']])
    return render(request,'catalogo.html',products=prod,q=q)

@app.post('/catalogo')
async def create_product(request:Request):
    f=await verified_form(request)
    try:
        pid=db.add_product(str(f.get('name','')),str(f.get('category','General')),
            n(f.get('markup'),30),str(f.get('mode','margin')),
            i(f.get('min_stock')),i(f.get('safety_days'),7),i(f.get('coverage_days'),30),
            str(f.get('ean','')).strip() or None)
        flash(request,f'Producto PRD-{pid:06d} creado.')
        return go(f'/producto/{pid}')
    except (ValueError,IntegrityError) as err:return fail(request,err,'/catalogo')

@app.get('/producto/{pid}')
def product_detail(request:Request,pid:int):
    p=db.get_product(pid)
    if not p:return Response('Producto no encontrado',status_code=404)
    os=db.get_offers(pid)
    return render(request,'producto.html',product=p,offers=os,suppliers=db.list_suppliers(),stock=db.stock_map().get(pid,0))

@app.post('/producto/{pid}')
async def edit_product(request:Request,pid:int):
    f=await verified_form(request)
    try:
        markup=n(f.get('markup'),30)
        mode=str(f.get('mode','margin'))
        if markup<0 or (mode=='margin' and markup>=100):raise ValueError('Margen inválido.')
        minimum=i(f.get('min_stock'))
        if minimum<0:raise ValueError('El stock mínimo no puede ser negativo.')
        db.edit_product(pid,name=str(f.get('name','')).strip(),category=str(f.get('category','General')),
            markup=markup,pricing_mode=mode,min_stock=minimum,
            safety_days=i(f.get('safety_days'),7),coverage_days=i(f.get('coverage_days'),30),ean=f.get('ean') or None)
        flash(request,'Producto actualizado.')
    except (ValueError,IntegrityError) as err:flash(request,str(err),'error')
    return go(f'/producto/{pid}')

@app.post('/producto/{pid}/oferta')
async def add_offer(request:Request,pid:int):
    f=await verified_form(request)
    try:
        db.save_offer(pid,i(f.get('supplier_id')),str(f.get('supplier_sku','')),
            parse_money(f.get('cost_pack')),n(f.get('units_per_pack'),1),
            n(f.get('freight_unit')),n(f.get('extra_unit')))
        flash(request,'Costo y referencia del proveedor actualizados.')
    except (ValueError,IntegrityError) as err:flash(request,str(err),'error')
    return go(f'/producto/{pid}')

@app.get('/producto/{pid}/etiqueta')
def barcode_page(request:Request,pid:int):
    p=db.get_product(pid)
    if not p:return Response('Producto no encontrado',status_code=404)
    from reportlab.graphics.barcode import createBarcodeDrawing
    from reportlab.graphics import renderSVG
    barcode=p['ean'] or p['barcode']
    drawing=createBarcodeDrawing('Code128',value=barcode,barHeight=44,humanReadable=True)
    svg=renderSVG.drawToString(drawing)
    if isinstance(svg,bytes):svg=svg.decode('utf-8')
    svg=svg[svg.index('<svg'):]
    return render(request,'etiqueta.html',product=p,barcode_svg=svg)

@app.get('/proveedores')
def proveedores(request:Request):
    sups=db.list_suppliers(); rows=db.get_offers()
    counts=defaultdict(int)
    for r in rows:counts[r['supplier_id']]+=1
    for s in sups:s['count']=counts[s['id']]
    return render(request,'proveedores.html',suppliers=sups)

@app.post('/proveedores')
async def add_supplier(request:Request):
    f=await verified_form(request)
    try:
        db.add_supplier(str(f.get('name','')),str(f.get('contact','')),i(f.get('lead_days'),7),n(f.get('freight_default')))
        flash(request,'Proveedor agregado.')
    except (ValueError,IntegrityError) as err:flash(request,'Ya existe o los datos del proveedor no son válidos.','error')
    return go('/proveedores')

@app.post('/proveedores/{sid}/editar')
async def update_supplier(request:Request,sid:int):
    f=await verified_form(request)
    try:
        db.edit_supplier(sid,str(f.get('contact','')),i(f.get('lead_days'),7),n(f.get('freight_default')))
        flash(request,'Proveedor actualizado.')
    except (ValueError,IntegrityError) as err:flash(request,str(err),'error')
    return go('/proveedores')

@app.get('/comparador')
def comparador(request:Request,q:str=''):
    groups=defaultdict(list)
    for offer in db.get_offers():groups[offer['product_id']].append(offer)
    entries=[]
    for pid,row in groups.items():
        valid=sorted([o for o in row if o['suggested'] is not None],key=lambda r:r['suggested'])
        if not valid:continue
        o=valid[0]
        if q and q.lower() not in (o['product_name']+' '+o['sku']).lower():continue
        entries.append({'id':pid,'name':o['product_name'],'sku':o['sku'],'count':len(row),
          'cheapest':valid[0],'most_expensive':valid[-1],
          'difference':valid[-1]['suggested']-valid[0]['suggested']})
    entries.sort(key=lambda o:o['difference'],reverse=True)
    return render(request,'comparador.html',entries=entries[:250],q=q)

@app.get('/inventario')
def inventario(request:Request,q:str=''):
    items=db.alerts()
    if q:items=[p for p in items if q.lower() in (p['sku']+' '+p['name']).lower()]
    items.sort(key=lambda p:(not p['alert'],p['name']))
    return render(request,'inventario.html',items=items[:400],q=q,suppliers=db.list_suppliers())

@app.post('/inventario')
async def add_stock_movement(request:Request):
    f=await verified_form(request)
    try:
        pid=i(f.get('pid'));q=i(f.get('qty'))
        if not pid or not q:raise ValueError('Elegí un producto y una cantidad distinta de cero.')
        if str(f.get('reason','')) not in ('COMPRA','AJUSTE','DEVOLUCION'):
            raise ValueError('Movimiento no permitido.')
        db.move_stock(pid,q,str(f.get('reason')),str(f.get('detail','')),
                      i(f.get('supplier_id')) or None)
        flash(request,f'Stock ajustado ({q:+d} unidades).')
    except (ValueError,IntegrityError) as err:flash(request,str(err),'error')
    return go('/inventario')

@app.get('/reposicion')
def reposicion(request:Request):
    rows=db.alerts()
    low=sorted([r for r in rows if r['alert']],key=lambda r:r['suggested_order'],reverse=True)
    return render(request,'reposicion.html',items=low,checked=len(rows))

@app.get('/ventas')
def ventas(request:Request):
    cart=request.session.get('cart',[])
    stock=db.stock_map()
    prods=db.list_products(limit=10000)
    byid={p['id']:p for p in prods}
    for l in cart:
        p=byid.get(l['product_id'],{})
        l['name']=p.get('name','Producto');l['sku']=p.get('sku','')
        l['subtotal']=l['qty']*l['price']
    prices={}
    for offer in db.get_offers():
        if offer['suggested'] is not None:
            pid=offer['product_id']
            prices[pid]=min(prices.get(pid,float('inf')),offer['suggested'])
    for p in prods:
        p['stock']=stock.get(p['id'],0)
        p['suggested']=round(prices.get(p['id'],0),2)
    total=sum(r['subtotal'] for r in cart)
    return render(request,'ventas.html',cart=cart,total=total,products=[p for p in prods if p['stock']>0],sales=db.recent_sales(12))

def append_to_cart(request:Request,pid:int,qty:int,price:float):
    """Shared validation for keyboard entry and USB/Bluetooth barcode readers."""
    product=db.get_product(pid)
    if not product:raise ValueError('Producto inexistente.')
    if qty<1 or price is None or price<0:raise ValueError('Cantidad o precio inválido.')
    cart=request.session.get('cart',[])
    old=next((x for x in cart if x['product_id']==pid),None)
    if not old and len(cart)>=18:raise ValueError('Máximo 18 productos distintos por comprobante.')
    stock=db.current_stock(pid)
    reserved=sum(x['qty'] for x in cart if x['product_id']==pid)
    if stock-reserved<qty:raise ValueError(f'Stock disponible para agregar: {max(stock-reserved,0)}.')
    if old:
        if abs(old['price']-price)>.001:raise ValueError('Quitá el producto antes de cambiar el precio.')
        old['qty']+=qty
    else:cart.append({'product_id':pid,'qty':qty,'price':price})
    request.session['cart']=cart
    return product

def pos_price(pid,cart):
    current=next((x for x in cart if x['product_id']==pid),None)
    if current:return current['price']
    prices=[o['suggested'] for o in db.get_offers(pid) if o['suggested'] is not None and o['suggested']>0]
    if not prices:raise ValueError('Producto sin precio sugerido. Cargá un costo o agregalo manualmente con un precio.')
    return round(min(prices),2)

def pos_cart_response(request,product):
    cart=request.session['cart']
    ids={x['product_id'] for x in cart}
    names={x['id']:x for x in db.get_products_by_ids(ids)}
    items=[{'product_id':r['product_id'],'name':names[r['product_id']]['name'],
            'sku':names[r['product_id']]['sku'],'qty':r['qty'],'price':r['price'],
            'subtotal':round(r['qty']*r['price'],2)} for r in cart]
    return JSONResponse({'ok':True,'name':product['name'],'sku':product['sku'],
        'quantity':next(x['qty'] for x in cart if x['product_id']==product['id']),
        'items':items,'total':round(sum(r['subtotal'] for r in items),2),
        'distinct':len(items)})

@app.get('/ventas/buscar')
def pos_search(request:Request,q:str=''):
    """Autocomplete: limited product matches, available quantity and best price."""
    q=q.strip()
    if len(q)<2:return JSONResponse({'results':[],'message':'Escribí al menos 2 caracteres.'})
    if len(q)>80:return JSONResponse({'results':[],'message':'La búsqueda no puede superar 80 caracteres.'},status_code=422)
    rows=db.search_pos_catalog(q,limit=12)
    cart={r['product_id']:r for r in request.session.get('cart',[])}
    for p in rows:
        old=cart.get(p['id'])
        p['in_cart']=old['qty'] if old else 0
        if old:p['price']=old['price']
    return JSONResponse({'results':rows,'message':'' if rows else 'No se encontraron productos para ese código o nombre.'})

@app.post('/ventas/seleccionar')
async def select_pos_result(request:Request):
    """Add exactly the selected product ID, even if supplier codes are ambiguous."""
    f=await verified_form(request)
    try:
        pid=int(str(f.get('pid','')))
        if pid<1:raise ValueError('Producto inválido.')
        product=db.get_product(pid)
        if not product:raise ValueError('Producto inexistente.')
        price=pos_price(pid,request.session.get('cart',[]))
        append_to_cart(request,pid,1,price)
        return pos_cart_response(request,product)
    except (ValueError,TypeError) as err:
        return JSONResponse({'ok':False,'error':str(err)},status_code=422)

@app.post('/ventas/escanear')
async def scan_to_cart(request:Request):
    """Small JSON response; scanners act as keyboards and normally send Enter."""
    f=await verified_form(request)
    try:
        product=db.find_product_by_scan(f.get('barcode',''))
        pid=product['id']
        price=pos_price(pid,request.session.get('cart',[]))
        append_to_cart(request,pid,1,price)
        return pos_cart_response(request,product)
    except ValueError as err:
        return JSONResponse({'ok':False,'error':str(err)},status_code=422)

@app.post('/ventas/agregar')
async def add_to_cart(request:Request):
    f=await verified_form(request);pid=i(f.get('pid'));qty=i(f.get('qty'));price=n(f.get('price'),None)
    try:
        append_to_cart(request,pid,qty,price)
        flash(request,'Producto agregado al carrito.')
    except ValueError as err:flash(request,str(err),'error')
    return go('/ventas')

@app.post('/ventas/quitar')
async def remove_cart(request:Request):
    f=await verified_form(request);pid=i(f.get('pid'))
    request.session['cart']=[r for r in request.session.get('cart',[]) if r['product_id']!=pid]
    return go('/ventas')

@app.post('/ventas/confirmar')
async def confirm_sale(request:Request):
    f=await verified_form(request)
    try:
        sid=db.create_sale(str(f.get('customer','Consumidor final')),request.session.get('cart',[]))
        request.session['cart']=[]
        flash(request,f'Venta interna #{sid} guardada. Stock descontado.')
        return go(f'/ventas/{sid}')
    except (ValueError,IntegrityError) as err:return fail(request,err,'/ventas')

@app.get('/ventas/{sid}')
def view_sale(request:Request,sid:int):
    head,lines=db.get_sale(sid)
    if not head:return Response('Comprobante no encontrado',status_code=404)
    return render(request,'comprobante.html',sale=head,lines=lines)

@app.get('/importar')
def importer(request:Request):
    return render(request,'importar.html',suppliers=db.list_suppliers())

@app.post('/importar/preview')
async def importer_preview(request:Request):
    f=await verified_form(request)
    up=f.get('file');sid=i(f.get('supplier_id'))
    if not up or not getattr(up,'filename',''):return fail(request,'Seleccioná un archivo.','/importar')
    if not sid:return fail(request,'Seleccioná un proveedor.','/importar')
    filename=Path(up.filename).name[:200]
    if filename.rsplit('.',1)[-1].lower() not in ('pdf','csv','xlsx'):
        return fail(request,'Formato admitido: PDF, CSV o XLSX.','/importar')
    try:
        data=await up.read(23*1024*1024+1)
        if len(data)>23*1024*1024:raise ValueError('Archivo demasiado grande: máximo 23 MB por importación.')
        if filename.lower().endswith('.pdf'):
            rows,extra=parse_pdf(data,filename,i(f.get('start_page'),1),i(f.get('page_count'),7),85)
        else:rows,extra=parse_sheet(data,filename,i(f.get('start_row'),1),85)
        if not rows:raise ValueError('No se detectaron productos.')
        existing=db.list_products(1200)
        for r in rows:
            match,score=suggest(r.get('descripcion',''),existing)
            r['suggestion']=next((p['sku'] for p in existing if p['id']==match),'') if match else ''
            r['score']=score
        key=secrets.token_hex(18)
        path=Path(tempfile.gettempdir())/('lef_preview_'+key+'.json')
        path.write_text(json.dumps({'supplier_id':sid,'filename':filename,'rows':rows},ensure_ascii=False),encoding='utf-8')
        request.session['preview_key']=key
        return render(request,'preview.html',rows=rows,extra=extra,filename=filename,
                      supplier=next((s['name'] for s in db.list_suppliers() if s['id']==sid),'-'),
                      candidates=existing)
    except Exception as err:
        return fail(request,f'No se pudo interpretar el archivo: {err}','/importar')

@app.post('/importar/guardar')
async def importer_save(request:Request):
    f=await verified_form(request)
    key=str(request.session.get('preview_key',''))
    if not re.fullmatch(r'[a-f0-9]{36}',key):return fail(request,'La vista previa expiró. Volvé a subir el archivo.','/importar')
    path=Path(tempfile.gettempdir())/('lef_preview_'+key+'.json')
    if not path.exists():return fail(request,'La vista previa ya no está disponible. Volvé a subir el archivo.','/importar')
    try:
        state=json.loads(path.read_text(encoding='utf8'))
        batch=[]
        sku_map={p['sku'].upper():p['id'] for p in db.list_products(limit=100000)}
        for j,row in enumerate(state['rows']):
            if f.get(f'use_{j}') is None:continue
            code=str(f.get(f'code_{j}',row['codigo_proveedor'])).strip()
            if not code:raise ValueError(f'Código sin completar, renglón {j+1}.')
            linked=str(f.get(f'link_{j}','')).strip().split(' ')[0].upper()
            target=None
            if linked:
                target=sku_map.get(linked)
                if not target:raise ValueError(f'SKU interno {linked} no existe.')
            cost=parse_money(f.get(f'cost_{j}',''))
            batch.append({'codigo_proveedor':code,'descripcion':str(f.get(f'name_{j}',row['descripcion'])),
                'product_id':target,'costo_pack':cost,
                'unidades_pack':n(f.get(f'units_{j}'),1),
                'flete_unit':n(f.get(f'freight_{j}')), 'extras_unit':n(f.get(f'extras_{j}'))})
        summary=db.import_batch(state['supplier_id'],state['filename'],batch)
        path.unlink(missing_ok=True)
        request.session.pop('preview_key',None)
        flash(request,f"{summary['rows']} referencias procesadas · {summary['new']} artículos nuevos · {summary['linked']} vinculados.")
        return go('/comparador')
    except (ValueError,IntegrityError) as err:return fail(request,err,'/importar')

@app.get('/exportar/productos')
def export_products(request:Request):
    return StreamingResponse(db.iter_products_csv(),media_type='text/csv; charset=utf-8',
         headers={'Content-Disposition':'attachment; filename="lef_productos.csv"'})

@app.get('/exportar/backup')
def export_backup(request:Request):
    return StreamingResponse(db.iter_backup_json(),media_type='application/json; charset=utf-8',
         headers={'Content-Disposition':f'attachment; filename="lef_backup_{datetime.utcnow():%Y%m%d}.json"'})

# Session layer must be OUTSIDE the CSRF/auth middleware.
app.add_middleware(SessionMiddleware,secret_key=APP_SECRET,https_only=IS_PRODUCTION,same_site='lax',max_age=86400)
