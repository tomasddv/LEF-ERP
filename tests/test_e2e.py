"""Integration suite: isolated SQLite DB, HTML navigation, CSRF, inventory, sales, imports."""
import io
import os
import re
from pathlib import Path
import tempfile

DB_TEMP=Path(tempfile.gettempdir())/('lef_test_'+str(os.getpid())+'.sqlite3')
os.environ['DATABASE_URL']='sqlite:///'+str(DB_TEMP)
os.environ.pop('APP_ENV',None)
os.environ['APP_PASSWORD']='demo123'
from fastapi.testclient import TestClient
from main import app
import storage as db


def csrf(client,url):
    page=client.get(url)
    assert page.status_code==200, (url,page.text[:200])
    return re.search(r'name="csrf" value="([^"]+)',page.text).group(1)


def test_erp():
    with TestClient(app) as c:
        assert c.get('/',follow_redirects=False).status_code==303
        tk=csrf(c,'/login')
        bad=c.post('/login',data={'csrf':tk,'password':'wrong'},follow_redirects=False)
        assert bad.status_code==303
        tk=csrf(c,'/login')
        good=c.post('/login',data={'csrf':tk,'password':'demo123'},follow_redirects=False)
        assert good.headers['location']=='/'
        tk=csrf(c,'/')
        # Should reject changing state without CSRF.
        assert c.post('/proveedores',data={'name':'Bad'}).status_code==403
        for supplier in ['ORO','Portafich']:
            r=c.post('/proveedores',data={'csrf':tk,'name':supplier,'lead_days':'8'},follow_redirects=False)
            assert r.status_code==303
        s1,s2=db.list_suppliers()
        assert s1['name']=='ORO' and s2['name']=='Portafich'
        add=c.post('/catalogo',data={'csrf':tk,'name':'Conector 1 vía hembra','category':'Conectores','markup':'30',
            'mode':'margin','min_stock':'2','coverage_days':'30','safety_days':'7'},follow_redirects=False)
        assert add.status_code==303
        p=db.list_products()[0];pid=p['id']
        for supplier,code,cost,freight in [(s1,'1001','1000','50'),(s2,'501','1400','0')]:
            r=c.post(f'/producto/{pid}/oferta',data={'csrf':tk,'supplier_id':supplier['id'],
               'supplier_sku':code,'cost_pack':cost,'units_per_pack':'1','freight_unit':freight,'extra_unit':'0'})
            assert r.status_code==200
        offers=db.get_offers(pid)
        assert len(offers)==2
        assert round(min(o['suggested'] for o in offers),2)==1500
        assert round(max(o['suggested'] for o in offers),2)==2000
        assert db.dashboard()['sku_count']==1
        page=c.get('/comparador')
        assert page.status_code==200 and b'1.500,00' in page.content and b'2.000,00' in page.content
        # No stock sale is blocked by DB.
        try:db.create_sale('Cliente',[{'product_id':pid,'qty':1,'price':1500}]);assert False
        except ValueError:pass
        r=c.post('/inventario',data={'csrf':tk,'pid':str(pid),'qty':'10','reason':'COMPRA','detail':'Remito A'})
        assert r.status_code==200
        assert db.stock_map()[pid]==10
        assert not [p for p in db.alerts() if p['alert']]
        # Barcode reader: internal Code128 and EAN with leading zeros must both work.
        assert c.post('/ventas/escanear',data={'barcode':p['sku']}).status_code==403
        for code in [p['sku'],p['sku']]:
            response=c.post('/ventas/escanear',data={'csrf':tk,'barcode':code})
            assert response.status_code==200, response.text
            assert response.json()['ok'] and response.json()['quantity'] in (1,2)
        # Search by internal SKU, supplier reference, name and factory EAN.
        assert c.get('/ventas/buscar?q=1').json()['results']==[]
        assert c.get('/ventas/buscar?q=1001').json()['results'][0]['id']==pid
        assert c.get('/ventas/buscar?q=501').json()['results'][0]['sku']==p['sku']
        assert c.get('/ventas/buscar?q=conector').json()['results'][0]['stock']==10
        assert c.get('/ventas/buscar?q=PRD-000001').json()['results'][0]['price']==1500
        assert c.get('/ventas/buscar?q=%25').json()['results']==[]  # wildcard is literal
        assert c.post('/ventas/seleccionar',data={'pid':pid}).status_code==403
        added=c.post('/ventas/seleccionar',data={'csrf':tk,'pid':pid})
        assert added.status_code==200 and added.json()['quantity']==3
        assert db.stock_map()[pid]==10
        assert 'posSearchInput' in c.get('/ventas').text
        assert 'posSearchResults' in c.get('/ventas').text
        c.post('/ventas/quitar',data={'csrf':tk,'pid':pid})
        for code in [p['sku'],p['sku']]:
            assert c.post('/ventas/escanear',data={'csrf':tk,'barcode':code}).status_code==200
        assert c.post('/ventas/seleccionar',data={'csrf':tk,'pid':'not-a-number'}).status_code==422
        assert len(c.get('/ventas').text)>0
        assert db.stock_map()[pid]==10  # still not sold
        assert c.post('/ventas/escanear',data={'csrf':tk,'barcode':'UNKNOWN'}).status_code==422
        db.edit_product(pid,ean='0001234567890')
        scanned=c.post('/ventas/escanear',data={'csrf':tk,'barcode':'0001234567890'})
        assert scanned.status_code==200 and scanned.json()['quantity']==3
        assert c.get('/ventas/buscar?q=000123').json()['results'][0]['ean']=='0001234567890'
        assert round(scanned.json()['total'],2)==4500
        # A manually overridden price is retained when scanning the same SKU.
        c.post('/ventas/quitar',data={'csrf':tk,'pid':pid})
        r=c.post('/ventas/agregar',data={'csrf':tk,'pid':pid,'qty':3,'price':'1800'})
        assert r.status_code==200
        same=c.post('/ventas/escanear',data={'csrf':tk,'barcode':p['sku']})
        assert same.status_code==200 and same.json()['quantity']==4
        assert same.json()['items'][0]['price']==1800
        c.post('/ventas/quitar',data={'csrf':tk,'pid':pid})
        r=c.post('/ventas/agregar',data={'csrf':tk,'pid':pid,'qty':3,'price':'1800'})
        assert r.status_code==200
        assert db.stock_map()[pid]==10 # cart doesn't deduct
        r=c.post('/ventas/confirmar',data={'csrf':tk,'customer':'Cliente prueba'})
        assert r.status_code==200
        assert db.stock_map()[pid]==7
        sales=db.recent_sales()
        assert len(sales)==1 and float(sales[0]['total'])==5400
        assert 'NO VÁLIDO COMO FACTURA' in c.get('/ventas/1').text
        assert c.get(f'/producto/{pid}/etiqueta').status_code==200
        assert c.get('/exportar/productos').status_code==200
        assert c.get('/exportar/backup').json()['data']['sales'][0]['total']==5400
        # Match original supplier code: update description shouldn't create duplicate product.
        sid=s1['id']
        db.import_batch(sid,'lista.csv',[{'codigo_proveedor':'1001','descripcion':'Otra descripción','costo_pack':1100,
            'unidades_pack':1,'flete_unit':50,'extras_unit':0}])
        assert db.dashboard()['sku_count']==1
        assert float(next(o for o in db.get_offers(pid) if o['supplier_id']==sid)['cost_pack'])==1100
        # A PDF without prices cannot erase an old supplier price.
        db.import_batch(sid,'catalogo.pdf',[{'codigo_proveedor':'1001','descripcion':'Oro sin precios',
            'costo_pack':None,'unidades_pack':1,'flete_unit':50,'extras_unit':0}])
        assert float(next(o for o in db.get_offers(pid) if o['supplier_id']==sid)['cost_pack'])==1100
        # CSV upload preview then save a genuinely new product.
        contents='Código;Descripción;Costo\nZ2;Conector macho testeado;100,50\n'.encode()
        r=c.post('/importar/preview',data={'csrf':tk,'supplier_id':sid,'start_row':'1'},
            files={'file':('lista.csv',contents,'text/csv')})
        assert r.status_code==200, r.text[:150]
        assert 'Conector macho testeado' in r.text
        r=c.post('/importar/guardar',data={'csrf':tk,'use_0':'on','code_0':'Z2','name_0':'Conector macho testeado',
            'cost_0':'100.50','units_0':'1','freight_0':'0','extras_0':'0','link_0':''})
        assert r.status_code==200,r.text[:300]
        assert len(db.list_products())==2
        new_product=next(r for r in db.list_products() if r['id'] != pid)
        assert c.post('/ventas/escanear',data={'csrf':tk,'barcode':new_product['barcode']}).status_code==422  # no price
        assert c.get('/ventas/buscar?q=Z2').json()['results'][0]['price'] is not None
        assert c.get('/ventas/buscar?q=Z2').json()['results'][0]['stock']==0
        assert c.post('/ventas/seleccionar',data={'csrf':tk,'pid':new_product['id']}).status_code==422
        # Stock cannot be oversubscribed in the cart, even by rapid repeated scans.
        for _ in range(7):
            assert c.post('/ventas/escanear',data={'csrf':tk,'barcode':p['sku']}).status_code==200
        assert c.post('/ventas/escanear',data={'csrf':tk,'barcode':p['sku']}).status_code==422
        assert db.stock_map()[pid]==7
        c.post('/ventas/quitar',data={'csrf':tk,'pid':pid})
        # Two products may not claim the same readable identifier.
        db.edit_product(new_product['id'],ean=p['sku'])
        collision=c.post('/ventas/escanear',data={'csrf':tk,'barcode':p['sku']})
        assert collision.status_code==422 and 'varios productos' in collision.json()['error']
        # Inventory must not allow negative adjustment.
        try:db.move_stock(pid,-99,'AJUSTE');assert False
        except ValueError:pass
        for endpoint in ('/','/catalogo','/proveedores','/comparador','/inventario','/ventas','/reposicion','/importar','/personalizacion'):
            result=c.get(endpoint)
            assert result.status_code==200 and 'LEF' in result.text
        # Appearance: persists in DB and across a new browser session, not just localStorage.
        theme = db.get_appearance()
        assert theme['background']=='#090f1a'
        assert 'name="chart_primary"' in c.get('/personalizacion').text
        params={**theme,'background':'#edf3f8','font_family':'Georgia','text_color':'#142337',
                'chart_primary':'#123456','chart_secondary':'#abcdef','chart_tertiary':'#ff9911',
                'accent_color':'#2277cc','csrf':tk}
        assert c.post('/personalizacion',data=params,follow_redirects=False).status_code==303
        changed=db.get_appearance()
        assert changed['font_family']=='Georgia' and changed['chart_secondary']=='#abcdef'
        assert '#edf3f8' in c.get('/').text
        dashboard=c.get('/').text
        assert 'Ventas por mes' in dashboard and 'Stock por categoría' in dashboard
        assert 'var(--chart-primary' in c.get('/static/style.css').text
        assert db.analytics_charts()['sales'][-1]['amount']==5400
        assert db.analytics_charts()['stock_categories'][0]['units']==7
        assert '"appearance"' in c.get('/exportar/backup').text
        bad={**params,'background':'red'}
        assert c.post('/personalizacion',data=bad,follow_redirects=False).status_code==303
        assert db.get_appearance()['background']=='#edf3f8'  # invalid input not persisted
        assert c.post('/personalizacion',data=params|{'csrf':'wrong'}).status_code==403
        with TestClient(app) as anon:
            assert anon.get('/personalizacion',follow_redirects=False).status_code==303
            login_csrf=csrf(anon,'/login')
            anon.post('/login',data={'csrf':login_csrf,'password':'demo123'})
            assert 'font_family' in anon.get('/personalizacion').text
            assert '#edf3f8' in anon.get('/').text
        print('PASSED: navigation, auth+CSRF, dual supplier prices, stock, sales, barcode, import, theme persistence and charts.')

if __name__=='__main__':
    try:test_erp()
    finally:DB_TEMP.unlink(missing_ok=True)
