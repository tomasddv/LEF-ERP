"""Bounded import preview: PDF native text, XLSX read-only, CSV streamed.
No OCR and no unreviewed automatic product merge.
"""
import csv
import io
import re
import unicodedata
from difflib import SequenceMatcher
from pricing import parse_money


def norm(v):
    s=unicodedata.normalize('NFKD',str(v or '')).encode('ascii','ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+',' ',s).strip()

FIELDS={
    'codigo_proveedor':['codigo','cod','sku','sku proveedor','articulo','art','referencia','codigo producto','codigo de articulo'],
    'descripcion':['descripcion','producto','nombre','detalle','articulo descripcion','description'],
    'costo_pack':['costo','precio','precio neto','precio lista','costo pack','precio compra','costo unitario','importe'],
    'unidades_pack':['unidades','unidades pack','cantidad caja','pack','multiplo'],
    'flete_unit':['flete','envio por unidad'], 'extras_unit':['extras','otros costos'],
}

def guess_column(head,key):
    options=FIELDS[key]
    normalized=[norm(h) for h in head]
    for needle in options:
        if needle in normalized:return normalized.index(needle)
    for i,h in enumerate(normalized):
        if any(n in h for n in options if len(n)>3):return i
    return None

def parse_sheet(data,filename,start_row=1,limit=85):
    ext=filename.rsplit('.',1)[-1].lower()
    if ext=='csv':
        for encoding in ('utf-8-sig','cp1252','latin-1'):
            try: content=data.decode(encoding);break
            except UnicodeDecodeError:pass
        dialect=csv.excel
        sniff=content[:3000]
        try: dialect=csv.Sniffer().sniff(sniff,delimiters=';,\t|')
        except csv.Error:pass
        reader=csv.reader(io.StringIO(content),dialect)
        rows=[]
        for ix,row in enumerate(reader):
            if ix>max(start_row+limit+30,15000): break
            rows.append(row)
    elif ext=='xlsx':
        from openpyxl import load_workbook
        wb=load_workbook(io.BytesIO(data),read_only=True,data_only=True)
        ws=wb.active
        rows=[]
        for ix,row in enumerate(ws.iter_rows(values_only=True)):
            if ix>max(start_row+limit+30,15000):break
            rows.append([str(v) if v is not None else '' for v in row])
        wb.close()
    else:
        raise ValueError('Subí un archivo .csv o .xlsx (no .xls).')
    if not rows:raise ValueError('La planilla está vacía.')
    best=0;best_score=-1
    for i,row in enumerate(rows[:25]):
        score=sum(guess_column(row,key) is not None for key in ('codigo_proveedor','descripcion','costo_pack'))
        if score>best_score:best=i;best_score=score
    headers=rows[best]
    columns={key:guess_column(headers,key) for key in FIELDS}
    # Fallback for lists with no headers: first column code, second description, third cost.
    if columns['codigo_proveedor'] is None: columns['codigo_proveedor']=0
    if columns['descripcion'] is None:columns['descripcion']=1 if len(headers)>1 else 0
    if columns['costo_pack'] is None and best_score==0:columns['costo_pack']=2 if len(headers)>2 else None
    out=[];count=0
    for raw in rows[best+1:]:
        if count<max(0,int(start_row)-1):count+=1;continue
        if len(out)>=limit:break
        def val(key):
            col=columns[key]
            return str(raw[col]).strip() if col is not None and col<len(raw) else ''
        code=val('codigo_proveedor');name=val('descripcion')
        count+=1
        if not code or not name or norm(code) in ('total','subtotal'):continue
        price=parse_money(val('costo_pack'))
        units=parse_money(val('unidades_pack'))
        out.append({'codigo_proveedor':code[:120],'descripcion':name[:260],'costo_pack':price,
                    'unidades_pack':units if units and units>0 else 1,
                    'flete_unit':parse_money(val('flete_unit')) or 0,
                    'extras_unit':parse_money(val('extras_unit')) or 0,'pagina':'-'})
    return out,{'format':'tabla','headers':headers[:15], 'columns':columns,'offset':start_row}

def parse_pdf(data,filename,start_page=1,page_count=7,limit=85):
    import fitz
    pdf=fitz.open(stream=data,filetype='pdf')
    start=max(0,int(start_page)-1)
    pages=max(1,min(12,int(page_count)))
    if start>=len(pdf):raise ValueError(f'El documento tiene {len(pdf)} páginas.')
    cover=norm(filename+' '+pdf[0].get_text()[:500])
    is_oro=('oro' in cover and 'portafich' not in cover)
    is_port=('portafich' in cover)
    out=[];seen=set()
    for page_num in range(start,min(len(pdf),start+pages)):
        page=pdf[page_num]
        if is_oro and (page_num<3 or page_num>=111):continue
        if is_port and page_num<8:continue
        blocks=page.get_text('dict')['blocks']
        spans=[s for b in blocks for line in b.get('lines',[]) for s in line.get('spans',[])]
        w=page.rect.width;h=page.rect.height
        for span in spans:
            t=span['text'].strip();code=None
            if is_port:
                m=re.fullmatch(r'ART\s+([\w/-]{2,18})',t,re.I)
                if m:code=m.group(1)
            elif is_oro:
                if span['size']>=10 and re.fullmatch(r'\d{4}[A-Za-z]?',t):code=t
            else:
                m=re.fullmatch(r'(?:ART(?:ICULO)?|SKU|C[ÓO]D(?:IGO)?|REF)\s*[:.#-]?\s*([\w/-]{2,18})',t,re.I)
                if m:code=m.group(1)
            if not code or code in seen:continue
            seen.add(code)
            x0,y0,x1,y1=span['bbox']
            if is_oro:cols=[(49,230),(225,404),(400,w-28)]
            else:cols=[(20,205),(200,388),(383,w-12)]
            cx=(x0+x1)/2
            xlo,xhi=min(cols,key=lambda r:abs((r[0]+r[1])/2-cx))
            description=[]
            for s in spans:
                sx,sy,_,_=s['bbox']
                if xlo-3<=sx<xhi and y1+1<=sy<min(h,y1+80):
                    txt=s['text'].strip()
                    if txt and not re.fullmatch(r'\d+\s*(V[ií]as?)?',txt,re.I):description.append((sy,sx,txt))
            description.sort()
            desc=' '.join(t for _,_,t in description)
            if is_oro: desc=re.split(r'\bContra(?:ficha|cha)\b',desc,flags=re.I)[0]
            desc=' '.join(desc.split())[:260]
            out.append({'codigo_proveedor':code,'descripcion':desc,'costo_pack':None,
                'unidades_pack':1,'flete_unit':0,'extras_unit':0,'pagina':page_num+1})
            if len(out)>=limit:break
        if len(out)>=limit:break
    total=len(pdf);pdf.close()
    if not out:
        raise ValueError('No se detectaron códigos. Probá otras páginas o una lista Excel. Los PDF escaneados sin texto necesitan OCR externo.')
    return out,{'format':'pdf','total_pages':total,'start_page':start_page,'page_count':pages}

def suggest(name,products):
    name=norm(name)
    if not name:return None,0
    best=None;score=0
    for p in products:
        ratio=SequenceMatcher(None,name,norm(p['name'])).ratio()
        if ratio>score:best=p;score=ratio
    return (best['id'] if best and score>=.65 else None),round(score*100)
