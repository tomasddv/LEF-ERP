"""LEF ERP database. SQLite locally, PostgreSQL (Neon) on Render.
No long-lived ORM identity maps and only two pooled external connections.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
from sqlalchemy import (create_engine, MetaData, Table, Column, Integer, String, Float,
                        Numeric, DateTime, ForeignKey, UniqueConstraint, select, func, and_, or_, desc, text, case)
from sqlalchemy.pool import NullPool
from pricing import landed_cost, suggested_price, reorder_calculation

# Upgrade-friendly: reuse the previous local NexoERP database if one exists.
# PostgreSQL installations keep using their existing DATABASE_URL unchanged.
LEGACY_LOCAL_DB = Path(__file__).parent / 'nexo_local.sqlite3'
LOCAL_DB = LEGACY_LOCAL_DB if LEGACY_LOCAL_DB.exists() else Path(__file__).parent / 'lef_local.sqlite3'
DB_URL = os.environ.get('DATABASE_URL') or 'sqlite:///' + str(LOCAL_DB)
if DB_URL.startswith('postgres://'):
    DB_URL = 'postgresql+psycopg://' + DB_URL[11:]
elif DB_URL.startswith('postgresql://'):
    DB_URL = 'postgresql+psycopg://' + DB_URL[13:]
IS_POSTGRES = DB_URL.startswith('postgresql+')
ENGINE = create_engine(DB_URL, pool_pre_ping=IS_POSTGRES,
    **({'pool_size': 2, 'max_overflow': 0, 'pool_recycle': 120, 'pool_timeout': 10} if IS_POSTGRES
       else {'poolclass': NullPool, 'connect_args': {'timeout': 20, 'check_same_thread': False}}))
META = MetaData()

suppliers = Table('suppliers', META,
    Column('id', Integer, primary_key=True), Column('name', String(150), unique=True, nullable=False),
    Column('contact', String(300), nullable=False, default=''),
    Column('lead_days', Integer, nullable=False, default=7),
    Column('freight_default', Numeric(14,2), nullable=False, default=0))
products = Table('products', META,
    Column('id', Integer, primary_key=True), Column('sku', String(40), unique=True),
    Column('name', String(260), nullable=False), Column('category', String(120), nullable=False, default='General'),
    Column('barcode', String(50), unique=True), Column('ean', String(30), unique=True),
    Column('markup', Float, nullable=False, default=30), Column('pricing_mode', String(20), nullable=False, default='margin'),
    Column('min_stock', Integer, nullable=False, default=0), Column('safety_days', Integer, nullable=False, default=7),
    Column('coverage_days', Integer, nullable=False, default=30),
    Column('created_at', DateTime, nullable=False, default=datetime.utcnow))
offers = Table('offers', META,
    Column('id', Integer, primary_key=True), Column('product_id', ForeignKey('products.id'), nullable=False),
    Column('supplier_id', ForeignKey('suppliers.id'), nullable=False),
    Column('supplier_sku', String(120), nullable=False), Column('cost_pack', Numeric(14,2)),
    Column('units_per_pack', Float, nullable=False, default=1),
    Column('freight_unit', Numeric(14,2), nullable=False, default=0),
    Column('extra_unit', Numeric(14,2), nullable=False, default=0),
    Column('updated_at', DateTime, nullable=False, default=datetime.utcnow),
    UniqueConstraint('supplier_id','supplier_sku',name='uq_supplier_sku'))
moves = Table('moves', META,
    Column('id', Integer, primary_key=True), Column('product_id', ForeignKey('products.id'), nullable=False),
    Column('delta', Integer, nullable=False), Column('reason', String(50), nullable=False),
    Column('detail', String(250), nullable=False, default=''),
    Column('supplier_id', ForeignKey('suppliers.id')), Column('cost_unit', Numeric(14,2)),
    Column('created_at', DateTime, nullable=False, default=datetime.utcnow))
sales = Table('sales', META, Column('id', Integer, primary_key=True),
    Column('customer', String(200), nullable=False), Column('total', Numeric(14,2), nullable=False),
    Column('created_at', DateTime, nullable=False, default=datetime.utcnow))
sale_lines = Table('sale_lines', META, Column('id', Integer, primary_key=True),
    Column('sale_id', ForeignKey('sales.id'), nullable=False),
    Column('product_id', ForeignKey('products.id'), nullable=False),
    Column('quantity', Integer, nullable=False), Column('price_unit', Numeric(14,2), nullable=False),
    Column('total', Numeric(14,2), nullable=False))
import_logs = Table('import_logs', META, Column('id', Integer, primary_key=True),
    Column('supplier_id', ForeignKey('suppliers.id'), nullable=False),
    Column('filename', String(240), nullable=False), Column('count_imported', Integer, nullable=False),
    Column('created_at', DateTime, nullable=False, default=datetime.utcnow))

# Business-wide appearance is persisted together with commercial data.
# A single row avoids one settings record per user on the free tier.
appearance = Table('appearance', META,
    Column('id', Integer, primary_key=True),
    Column('json_value', String(1800), nullable=False))

THEME_DEFAULTS = {
    'background': '#090f1a', 'font_family': 'DM Sans',
    'text_color': '#ebf3fa', 'accent_color': '#62ebc2',
    'chart_primary': '#62ebc2', 'chart_secondary': '#79bcff',
    'chart_tertiary': '#a19cff',
}
THEME_FONTS = {'DM Sans','Manrope','Arial','Verdana','Georgia'}

def get_appearance():
    import json
    raw=one_row(select(appearance.c.json_value).where(appearance.c.id==1))
    try:
        values=json.loads(raw['json_value']) if raw else {}
    except (ValueError, TypeError):
        values={}
    return {**THEME_DEFAULTS,**{k:v for k,v in values.items() if k in THEME_DEFAULTS}}

def save_appearance(data):
    import json, re
    values={}
    for key,default in THEME_DEFAULTS.items():
        val=str(data.get(key, default)).strip()
        if key=='font_family':
            if val not in THEME_FONTS:raise ValueError('Tipografía no admitida.')
        elif not re.fullmatch(r'#[0-9a-fA-F]{6}',val):
            raise ValueError('Los colores deben tener formato hexadecimal válido (#RRGGBB).')
        values[key]=val
    with ENGINE.begin() as c:
        current=c.execute(select(appearance.c.id).where(appearance.c.id==1)).first()
        if current:c.execute(appearance.update().where(appearance.c.id==1).values(json_value=json.dumps(values)))
        else:c.execute(appearance.insert().values(id=1,json_value=json.dumps(values)))
    return values

def analytics_charts(months=6):
    """Small DB aggregates: no Pandas/plotting libraries or unbounded sales fetch."""
    from calendar import monthrange
    today=datetime.utcnow()
    month_names=['Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic']
    series=[]
    with ENGINE.connect() as c:
        for offset in range(months-1,-1,-1):
            month_index=today.year*12+(today.month-1)-offset
            year,mon=divmod(month_index,12)
            start=datetime(year,mon+1,1)
            end=datetime(year+1,1,1) if mon==11 else datetime(year,mon+2,1)
            amount=c.execute(select(func.coalesce(func.sum(sales.c.total),0)).where(
                and_(sales.c.created_at>=start,sales.c.created_at<end))).scalar()
            series.append({'label':f'{month_names[mon]} {str(year)[2:]}','amount':float(amount)})
        category_stock=c.execute(select(products.c.category,func.sum(moves.c.delta).label('qty'))
            .select_from(products.join(moves,products.c.id==moves.c.product_id))
            .group_by(products.c.category)
            .order_by(desc(func.sum(moves.c.delta))).limit(6)).all()
    bars=[{'label':cat or 'General','units':max(int(units or 0),0)} for cat,units in category_stock]
    total_max=max((m['amount'] for m in series),default=0)
    qty_max=max((b['units'] for b in bars),default=0)
    for m in series:m['pct']=round(m['amount']/total_max*100,1) if total_max else 0
    for b in bars:b['pct']=round(b['units']/qty_max*100,1) if qty_max else 0
    return {'sales':series,'stock_categories':bars}

def init():
    META.create_all(ENGINE)

def all_rows(stmt):
    with ENGINE.connect() as c: return [dict(r) for r in c.execute(stmt).mappings()]

def one_row(stmt):
    with ENGINE.connect() as c:
        row=c.execute(stmt).mappings().first()
        return dict(row) if row else None

def add_supplier(name,contact='',lead_days=7,freight_default=0):
    with ENGINE.begin() as c:
        return c.execute(suppliers.insert().values(name=name.strip(),contact=contact,
            lead_days=int(lead_days),freight_default=Decimal(str(freight_default)))).inserted_primary_key[0]

def edit_supplier(sid,contact,lead_days,freight_default):
    if int(lead_days)<0 or float(freight_default)<0:raise ValueError('Plazo o flete inválido.')
    with ENGINE.begin() as c:
        c.execute(suppliers.update().where(suppliers.c.id==int(sid)).values(
            contact=str(contact)[:300],lead_days=int(lead_days),
            freight_default=Decimal(str(freight_default))))

def add_product(name, category='General', markup=30, mode='margin',min_stock=0,safety_days=7,coverage_days=30,ean=None):
    if not name.strip(): raise ValueError('Ingresá una descripción.')
    if float(markup)<0 or (mode=='margin' and float(markup)>=100): raise ValueError('Margen inválido: debe ser entre 0% y menos de 100%.')
    if int(min_stock)<0: raise ValueError('Stock mínimo no puede ser negativo.')
    with ENGINE.begin() as c:
        pid=c.execute(products.insert().values(name=name.strip(),category=category.strip() or 'General',
            markup=float(markup),pricing_mode=mode,min_stock=int(min_stock),
            safety_days=int(safety_days),coverage_days=int(coverage_days),ean=ean or None)).inserted_primary_key[0]
        sku=f'PRD-{pid:06d}'
        c.execute(products.update().where(products.c.id==pid).values(sku=sku,barcode=sku))
        return pid

def edit_product(pid,**kw):
    with ENGINE.begin() as c:
        c.execute(products.update().where(products.c.id==pid).values(**kw))

def save_offer(product_id,supplier_id,supplier_sku,cost_pack=None,units_per_pack=1,freight_unit=0,extra_unit=0):
    if not str(supplier_sku).strip(): raise ValueError('Falta código del proveedor.')
    if float(units_per_pack)<=0: raise ValueError('Unidades por envase debe ser positivo.')
    with ENGINE.begin() as c:
        _save_offer(c,product_id,supplier_id,supplier_sku,cost_pack,units_per_pack,freight_unit,extra_unit)

def _save_offer(c,product_id,supplier_id,supplier_sku,cost_pack,units_per_pack,freight_unit,extra_unit):
    existing=c.execute(select(offers).where(and_(offers.c.supplier_id==int(supplier_id),
                    offers.c.supplier_sku==str(supplier_sku).strip()))).mappings().first()
    if float(units_per_pack)<=0:raise ValueError('Unidades por paquete inválidas.')
    if float(freight_unit)<0 or float(extra_unit)<0:raise ValueError('Flete y extras no pueden ser negativos.')
    fields=dict(product_id=int(product_id),supplier_id=int(supplier_id),supplier_sku=str(supplier_sku).strip(),
        units_per_pack=float(units_per_pack),freight_unit=Decimal(str(freight_unit)),
        extra_unit=Decimal(str(extra_unit)),updated_at=datetime.utcnow())
    # A catalogue without cost MUST NOT overwrite an already loaded supplier price.
    if cost_pack is not None and str(cost_pack).strip()!='':
        if Decimal(str(cost_pack))<0: raise ValueError('Costo negativo.')
        fields['cost_pack']=Decimal(str(cost_pack))
    if existing and cost_pack is None:
        if float(units_per_pack)==1:fields.pop('units_per_pack',None)
        if float(freight_unit)==0:fields.pop('freight_unit',None)
        if float(extra_unit)==0:fields.pop('extra_unit',None)
    if existing:
        if int(existing['product_id'])!=int(product_id):
            raise ValueError(f"El código {supplier_sku} ya pertenece al producto interno {existing['product_id']}; revisar vínculo.")
        c.execute(offers.update().where(offers.c.id==existing['id']).values(**fields))
    else:
        c.execute(offers.insert().values(**fields))

def list_suppliers(): return all_rows(select(suppliers).order_by(suppliers.c.name))
def list_products(limit=400,q=''):
    stmt=select(products).order_by(products.c.name).limit(limit)
    if q: stmt=stmt.where((products.c.name.ilike('%'+q+'%')) | products.c.sku.ilike('%'+q+'%') | products.c.category.ilike('%'+q+'%'))
    return all_rows(stmt)

def get_product(pid): return one_row(select(products).where(products.c.id==int(pid)))

def get_products_by_ids(ids):
    ids=list(ids)
    return all_rows(select(products).where(products.c.id.in_(ids))) if ids else []

def current_stock(pid):
    with ENGINE.connect() as c:return stock_for(c,int(pid))

def find_product_by_scan(code):
    """Resolve scanner input against EAN, internal barcode or SKU, without fuzzy matching.

    Never guess which product to sell if independent identifiers collide.
    Preserve leading zeros in EAN/UPC codes.
    """
    code=str(code or '').strip()
    if not code or len(code)>80:raise ValueError('Código vacío o demasiado largo.')
    rows=all_rows(select(products).where(or_(products.c.ean==code,
        products.c.barcode==code,func.upper(products.c.sku)==code.upper())).limit(2))
    if len(rows)>1:raise ValueError('Código compartido por varios productos. Revisá los EAN del catálogo.')
    if not rows:raise ValueError(f'Código {code} no encontrado. Registralo en Catálogo o verificá el EAN.')
    return rows[0]

def search_pos_catalog(term, limit=12):
    """Limited, case-insensitive POS lookup, including supplier reference codes.

    All lookups are performed in PostgreSQL/SQLite, not by downloading the
    entire product catalog into the browser. A code shared by suppliers
    can return multiple products for the cashier to choose explicitly.
    """
    term=str(term or '').strip()
    if len(term)<2 or len(term)>80:return []
    # Escape LIKE wildcards typed by users, keeping their intent literal.
    escaped=term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
    phrase=f'%{escaped}%'
    prefix=f'{escaped}%'
    match_supplier=select(offers.c.id).where(and_(
        offers.c.product_id==products.c.id,
        offers.c.supplier_sku.ilike(phrase,escape='\\'))).exists()
    exact_supplier=select(offers.c.id).where(and_(
        offers.c.product_id==products.c.id,
        func.lower(offers.c.supplier_sku)==term.lower())).exists()
    tests=[products.c.sku.ilike(phrase,escape='\\'),
           products.c.ean.ilike(phrase,escape='\\'),
           products.c.barcode.ilike(phrase,escape='\\'),
           products.c.name.ilike(phrase,escape='\\'),match_supplier]
    rank=case((or_(func.lower(products.c.sku)==term.lower(),
                  func.lower(products.c.ean)==term.lower(),
                  func.lower(products.c.barcode)==term.lower(),exact_supplier),0),
              (or_(products.c.sku.ilike(prefix,escape='\\'),
                   products.c.ean.ilike(prefix,escape='\\'),
                   products.c.name.ilike(prefix,escape='\\')),1),else_=2)
    rows=all_rows(select(products).where(or_(*tests)).order_by(rank,products.c.name,products.c.id).limit(limit))
    if not rows:return []
    ids=[r['id'] for r in rows]
    stock_rows=all_rows(select(moves.c.product_id,func.sum(moves.c.delta).label('qty'))
        .where(moves.c.product_id.in_(ids)).group_by(moves.c.product_id))
    stocks={r['product_id']:int(r['qty'] or 0) for r in stock_rows}
    offer_rows=all_rows(select(offers,suppliers.c.name.label('supplier'))
        .join(suppliers,offers.c.supplier_id==suppliers.c.id)
        .where(offers.c.product_id.in_(ids)).order_by(suppliers.c.name))
    byproduct=defaultdict(list)
    for o in offer_rows:byproduct[o['product_id']].append(o)
    output=[]
    for p in rows:
        prices=[]
        codes=[]
        for o in byproduct[p['id']]:
            codes.append({'code':o['supplier_sku'],'supplier':o['supplier']})
            landed=landed_cost(float(o['cost_pack']) if o['cost_pack'] is not None else None,
                float(o['units_per_pack']),float(o['freight_unit']),float(o['extra_unit']))
            price=suggested_price(landed,p['markup'],p['pricing_mode'])
            if price is not None and price>0:prices.append(price)
        # Show codes that match the query first, with a small display limit.
        codes.sort(key=lambda c:(term.lower() not in c['code'].lower(),c['supplier']))
        output.append({'id':p['id'],'sku':p['sku'],'ean':p['ean'] or '',
                       'name':p['name'],'category':p['category'],
                       'stock':stocks.get(p['id'],0),
                       'price':round(min(prices),2) if prices else None,
                       'supplier_codes':codes[:3]})
    return output

def get_offers(product_id=None):
    stmt=select(offers,suppliers.c.name.label('supplier'),products.c.name.label('product_name'),
               products.c.sku,products.c.markup,products.c.pricing_mode,products.c.category)
    stmt=stmt.join(suppliers,offers.c.supplier_id==suppliers.c.id).join(products,offers.c.product_id==products.c.id)
    if product_id:stmt=stmt.where(offers.c.product_id==int(product_id))
    result=all_rows(stmt.order_by(products.c.name,suppliers.c.name))
    for r in result:
        c=landed_cost(float(r['cost_pack']) if r['cost_pack'] is not None else None,
            float(r['units_per_pack']),float(r['freight_unit']),float(r['extra_unit']))
        r['landed_cost']=c
        r['suggested']=suggested_price(c,r['markup'],r['pricing_mode'])
    return result

def stock_map():
    return {r['product_id']:int(r['qty']) for r in all_rows(select(moves.c.product_id,
        func.sum(moves.c.delta).label('qty')).group_by(moves.c.product_id))}

def stock_for(c,pid,lock=False):
    if lock and IS_POSTGRES:
        c.execute(select(products.c.id).where(products.c.id==pid).with_for_update()).first()
    return int(c.execute(select(func.coalesce(func.sum(moves.c.delta),0)).where(moves.c.product_id==pid)).scalar_one())

def move_stock(pid,delta,reason,detail='',supplier_id=None):
    delta=int(delta)
    if not delta:raise ValueError('La cantidad debe ser distinta de cero.')
    with ENGINE.begin() as c:
        available=stock_for(c,int(pid),True)
        if available+delta<0:raise ValueError(f'Stock insuficiente: hay {available} unidades.')
        c.execute(moves.insert().values(product_id=int(pid),delta=delta,
            reason=reason,detail=detail[:240],supplier_id=supplier_id or None))

def create_sale(customer,cart):
    if not cart:raise ValueError('El carrito está vacío.')
    grouped={}
    for item in cart:
        pid=int(item['product_id']);qty=int(item['qty']);price=Decimal(str(item['price']))
        if qty<1 or price<0:raise ValueError('Cantidad o precio inválido.')
        if pid not in grouped:grouped[pid]=dict(qty=0,price=price)
        if grouped[pid]['price']!=price:raise ValueError('El mismo producto no puede tener dos precios distintos.')
        grouped[pid]['qty']+=qty
    with ENGINE.begin() as c:
        for pid,detail in sorted(grouped.items()):
            current=stock_for(c,pid,True)
            if current<detail['qty']:raise ValueError(f'Stock insuficiente para {pid}: disponible {current}.')
        total=sum((r['price']*r['qty'] for r in grouped.values()),Decimal('0'))
        sid=c.execute(sales.insert().values(customer=(customer or 'Consumidor final').strip(),total=total)).inserted_primary_key[0]
        for pid,detail in grouped.items():
            c.execute(sale_lines.insert().values(sale_id=sid,product_id=pid,quantity=detail['qty'],
                price_unit=detail['price'],total=detail['price']*detail['qty']))
            c.execute(moves.insert().values(product_id=pid,delta=-detail['qty'],reason='VENTA',detail=f'Venta interna #{sid}'))
        return sid

def get_sale(sid):
    head=one_row(select(sales).where(sales.c.id==sid))
    lines=all_rows(select(sale_lines,products.c.name,products.c.sku).join(products,sale_lines.c.product_id==products.c.id).where(sale_lines.c.sale_id==sid))
    return head,lines

def recent_sales(limit=8): return all_rows(select(sales).order_by(sales.c.id.desc()).limit(limit))

def alerts():
    prods=list_products(limit=100000)
    stocks=stock_map()
    cutoff=datetime.utcnow()-timedelta(days=90)
    sold=all_rows(select(sale_lines.c.product_id,func.sum(sale_lines.c.quantity).label('sold'))
        .join(sales,sales.c.id==sale_lines.c.sale_id)
        .where(sales.c.created_at>=cutoff).group_by(sale_lines.c.product_id))
    sales_map={r['product_id']:int(r['sold']) for r in sold}
    sups=all_rows(select(offers.c.product_id,func.min(suppliers.c.lead_days).label('lead'))
        .join(suppliers,offers.c.supplier_id==suppliers.c.id).group_by(offers.c.product_id))
    lead_map={r['product_id']:int(r['lead'] or 7) for r in sups}
    result=[]
    for p in prods:
        s=stocks.get(p['id'],0)
        calc=reorder_calculation(s,sales_map.get(p['id'],0),p['min_stock'],
            lead_map.get(p['id'],7),p['coverage_days'],p['safety_days'])
        result.append({**p,'stock':s,**calc})
    return result

def dashboard():
    goods=alerts(); all_o=get_offers()
    cheapest={}
    for o in all_o:
        if o['landed_cost'] is not None:
            cheapest[o['product_id']]=min(cheapest.get(o['product_id'],float('inf')),o['landed_cost'])
    valuation=sum(p['stock']*cheapest.get(p['id'],0) for p in goods)
    since=datetime.utcnow()-timedelta(days=30)
    with ENGINE.connect() as c:
        month_total=float(c.execute(select(func.coalesce(func.sum(sales.c.total),0)).where(sales.c.created_at>=since)).scalar_one())
        month_count=int(c.execute(select(func.count()).select_from(sales).where(sales.c.created_at>=since)).scalar_one())
    return {'sku_count':len(goods),'supplier_count':len(list_suppliers()),
        'low_count':sum(bool(p['alert']) for p in goods),'stock_units':sum(p['stock'] for p in goods),
        'stock_value':valuation,'monthly_sales':month_total,'sales_count':month_count,
        'low_products':[p for p in goods if p['alert']][:7], 'recent_sales':recent_sales(6)}

def import_batch(supplier_id,filename,rows):
    """One atomic import. Never silently match product identities by name."""
    if not rows:raise ValueError('No se seleccionaron artículos.')
    if len(rows)>300:raise ValueError('Se permiten hasta 300 artículos por lote.')
    added=0; linked=0;seen=set()
    with ENGINE.begin() as c:
        for r in rows:
            code=str(r['codigo_proveedor']).strip()
            if not code:raise ValueError('Falta código de proveedor.')
            if code in seen:raise ValueError(f'Código repetido en lote: {code}')
            seen.add(code)
            found=c.execute(select(offers).where(and_(offers.c.supplier_id==int(supplier_id),offers.c.supplier_sku==code))).mappings().first()
            selected=r.get('product_id')
            if found:
                pid=int(found['product_id'])
                if selected and int(selected)!=pid:raise ValueError(f'Código {code} ya asociado a otro producto.')
            elif selected:
                pid=int(selected)
                if not c.execute(select(products.c.id).where(products.c.id==pid)).first():raise ValueError(f'Producto interno {pid} no existe.')
                linked+=1
            else:
                name=str(r.get('descripcion') or '').strip()
                if not name:raise ValueError(f'Falta descripción del producto {code}.')
                pid=c.execute(products.insert().values(name=name[:260],category='Importados')).inserted_primary_key[0]
                internal=f'PRD-{pid:06d}'
                c.execute(products.update().where(products.c.id==pid).values(sku=internal,barcode=internal))
                added+=1
            _save_offer(c,pid,int(supplier_id),code,r.get('costo_pack'),
                float(r.get('unidades_pack') or 1),float(r.get('flete_unit') or 0),float(r.get('extras_unit') or 0))
        c.execute(import_logs.insert().values(supplier_id=int(supplier_id),filename=filename[:240],count_imported=len(rows)))
    return {'rows':len(rows),'new':added,'linked':linked}

def full_backup():
    names={'suppliers':suppliers,'products':products,'offers':offers,'moves':moves,'sales':sales,
           'sale_lines':sale_lines,'import_logs':import_logs,'appearance':appearance}
    return {name:[{key:(v.isoformat() if isinstance(v,datetime) else float(v) if isinstance(v,Decimal) else v)
                   for key,v in r.items()} for r in all_rows(select(tab))] for name,tab in names.items()}


def iter_backup_json():
    """Stream large backups instead of accumulating entire data set in RAM."""
    import json
    tables={'suppliers':suppliers,'products':products,'offers':offers,'moves':moves,
            'sales':sales,'sale_lines':sale_lines,'import_logs':import_logs,'appearance':appearance}
    yield '{"kind":"lef-erp-database-backup","exported_at":'+json.dumps(datetime.utcnow().isoformat()+'Z')+',"data":{'
    with ENGINE.connect() as c:
        for j,(key,tab) in enumerate(tables.items()):
            yield (',' if j else '')+json.dumps(key)+':['
            first=True
            stream=c.execution_options(stream_results=True).execute(select(tab)).mappings()
            for r in stream:
                clean={key: (value.isoformat() if isinstance(value,datetime) else float(value) if isinstance(value,Decimal) else value)
                    for key,value in dict(r).items()}
                yield ('' if first else ',')+json.dumps(clean,ensure_ascii=False)
                first=False
            stream.close()
            yield ']'
    yield '}}'


def iter_products_csv():
    import csv
    from io import StringIO
    output=StringIO()
    def line(row):
        output.seek(0);output.truncate(0)
        csv.writer(output,delimiter=';').writerow(row)
        return output.getvalue()
    yield '\ufeff'
    yield line(['sku','nombre','categoria','ean','markup','modo','stock_minimo','dias_seguridad','dias_cobertura'])
    with ENGINE.connect() as c:
        for p in c.execution_options(stream_results=True).execute(select(products)).mappings():
            yield line([p['sku'],p['name'],p['category'],p['ean'],p['markup'],p['pricing_mode'],
                        p['min_stock'],p['safety_days'],p['coverage_days']])
