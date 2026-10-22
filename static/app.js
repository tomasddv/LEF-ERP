// Vanilla JS: no UI framework, no runtime dependencies.
document.querySelectorAll('[data-open-modal]').forEach(el=>el.addEventListener('click',()=>{const node=document.getElementById(el.dataset.openModal);if(node){node.classList.add('open');node.querySelector('input:not([type=hidden])')?.focus();}}));
document.querySelectorAll('[data-close-modal]').forEach(el=>el.addEventListener('click',()=>el.closest('.modal-backdrop').classList.remove('open')));
document.querySelectorAll('.modal-backdrop').forEach(el=>el.addEventListener('click',e=>{if(e.target===el)el.classList.remove('open')}));
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('.modal-backdrop.open').forEach(el=>el.classList.remove('open'))});
document.querySelectorAll('.drop-zone input[type=file]').forEach(el=>el.addEventListener('change',()=>{let zone=el.closest('.drop-zone');zone.classList.add('chosen');zone.querySelector('strong').textContent=el.files[0]?.name||'Seleccionar archivo';}));
// Price entered at point of sale is explicit; no unnoticed automatic price selection.

// Suggest the configured supplier freight; user can override on each offer.
const supplierChoice=document.querySelector('form[action$="/oferta"] select[name="supplier_id"]');
if(supplierChoice){supplierChoice.addEventListener('change',()=>{const field=supplierChoice.closest('form').querySelector('[name="freight_unit"]');if(field)field.value=supplierChoice.selectedOptions[0].dataset.freight||'0';});supplierChoice.dispatchEvent(new Event('change'));}

const saleProduct=document.getElementById('saleProduct');
if(saleProduct){saleProduct.addEventListener('change',()=>{const price=saleProduct.closest('form').querySelector('input[name="price"]');const suggested=saleProduct.selectedOptions[0]?.dataset.price;if(price && suggested && Number(suggested)>0)price.value=suggested;});}

// LEF visual editor, no external chart or theme dependencies.
(() => {
  const editor = document.getElementById('appearanceForm');
  if (!editor) return;
  const defaults = {background:'#090f1a',font_family:'DM Sans',text_color:'#ebf3fa',accent_color:'#62ebc2',chart_primary:'#62ebc2',chart_secondary:'#79bcff',chart_tertiary:'#a19cff'};
  const presets = {
    dark:{...defaults},
    ocean:{...defaults, background:'#0b2431',text_color:'#f3fbff',accent_color:'#2dd4bf',chart_primary:'#2dd4bf',chart_secondary:'#5bbbf5',chart_tertiary:'#ffcb77',font_family:'Manrope'},
    plum:{...defaults,background:'#22172c',text_color:'#f8ecff',accent_color:'#ef99e8',chart_primary:'#ef99e8',chart_secondary:'#a5a2ff',chart_tertiary:'#f8cc8b',font_family:'Georgia'},
    light:{...defaults,background:'#edf3f8',text_color:'#142337',accent_color:'#2576ca',chart_primary:'#2576ca',chart_secondary:'#00a189',chart_tertiary:'#935fd5',font_family:'Arial'},
  };
  const cssFont = name => name==='Georgia'?'Georgia,serif':`'${name}',sans-serif`;
  const getField = name => editor.elements.namedItem(name);
  const hexToRgb = hex => [1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
  const blend = (a,b,t) => '#'+hexToRgb(a).map((v,i)=>Math.round(v*(1-t)+hexToRgb(b)[i]*t).toString(16).padStart(2,'0')).join('');
  const luminance = hex => hexToRgb(hex).map(x=>{const s=x/255;return s<=.04045?s/12.92:Math.pow((s+.055)/1.055,2.4)}).reduce((sum,n,i)=>sum+n*[.2126,.7152,.0722][i],0);
  const colors = () => Object.fromEntries(Object.keys(defaults).map(k=>[k,getField(k).value]));
  const apply = () => {
    const v=colors(), light=luminance(v.background)>.27;
    const root=document.body.style;
    const css={
      '--bg':v.background,
      '--side':blend(v.background,light?'#dbe5f0':'#172e49',.23),
      '--panel':blend(v.background,light?'#ffffff':'#344660',light?.74:.15),
      '--panel2':blend(v.background,light?'#ffffff':'#384a65',light?.57:.24),
      '--field-bg':blend(v.background,light?'#ffffff':'#152b43',light?.74:.14),
      '--border':blend(v.background,light?'#506681':'#9eb2ce',.29),
      '--txt':v.text_color,
      '--muted':light?'#52677c':'#9fb1c5',
      '--teal':v.accent_color,
      '--chart-primary':v.chart_primary,
      '--chart-secondary':v.chart_secondary,
      '--chart-tertiary':v.chart_tertiary,
      '--ui-font':cssFont(v.font_family),
    };
    for(const [key,val] of Object.entries(css))root.setProperty(key,val);
    document.querySelectorAll('[data-color-label]').forEach(output=>output.textContent=v[output.dataset.colorLabel]);
    const contrastA=luminance(v.background),contrastB=luminance(v.text_color);
    const contrast=(Math.max(contrastA,contrastB)+.05)/(Math.min(contrastA,contrastB)+.05);
    const notice=document.getElementById('contrastNotice');
    notice.classList.toggle('is-warning',contrast<4.5);
    notice.textContent=contrast<4.5?'⚠ El contraste entre fondo y texto puede dificultar la lectura. Probá otro color.':'Buen contraste: el diseño se ve cómodo de leer.';
    document.getElementById('fontPreview').style.fontFamily=cssFont(v.font_family);
    document.querySelectorAll('[data-theme-preset]').forEach(button=>{
      const isMatch=Object.entries(presets[button.dataset.themePreset]).every(([key,val])=>v[key].toLowerCase()===val.toLowerCase());
      button.classList.toggle('selected',isMatch);
      button.setAttribute('aria-pressed',String(isMatch));
    });
  };
  const setValues = next=>{for(const [key,val] of Object.entries(next))getField(key).value=val;apply()};
  document.querySelectorAll('[data-theme-preset]').forEach(button=>button.addEventListener('click',()=>setValues(presets[button.dataset.themePreset])));
  document.getElementById('resetAppearance').addEventListener('click',()=>setValues(defaults));
  editor.addEventListener('input',apply);
  editor.addEventListener('change',apply);
  apply();
})();

// Keyboard-wedge scanner (USB/Bluetooth HID). This adds only ~4 KB and no libraries.
(() => {
  const form = document.getElementById('scanForm');
  if (!form) return;
  const codeInput = document.getElementById('scanCode');
  const status = document.getElementById('scanStatus');
  const list = document.getElementById('cartList');
  const count = document.getElementById('cartCount');
  const total = document.getElementById('cartTotal');
  const confirm = document.getElementById('confirmSale');
  const csrf = form.elements.namedItem('csrf').value;
  const money = n => new Intl.NumberFormat('es-AR', {style:'currency',currency:'ARS'}).format(Number(n)||0);
  let pending = Promise.resolve();
  let audio;
  const beep = ok => {
    try {
      const Audio = window.AudioContext || window.webkitAudioContext;
      if (!Audio) return;
      audio ??= new Audio();
      if (audio.state === 'suspended') audio.resume().catch(()=>{});
      const oscillator=audio.createOscillator(), gain=audio.createGain();
      oscillator.type='sine'; oscillator.frequency.value=ok?990:240;
      gain.gain.setValueAtTime(.045,audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(.001,audio.currentTime+.11);
      oscillator.connect(gain);gain.connect(audio.destination);
      oscillator.start();oscillator.stop(audio.currentTime+.12);
    } catch (_) { /* The visual status is enough if audio is unavailable. */ }
  };
  const elem=(tag,className,text)=>{
    const x=document.createElement(tag);
    if(className)x.className=className;
    if(text!==undefined)x.textContent=String(text);
    return x;
  };
  const renderCart = data => {
    list.replaceChildren();
    for (const row of data.items) {
      const wrapper=elem('div','cart-row');
      wrapper.appendChild(elem('div','product-badge',row.name.slice(0,2).toUpperCase()));
      const info=elem('div','cart-line');
      info.appendChild(elem('strong',null,row.name));
      info.appendChild(elem('small',null,`${row.qty} × ${money(row.price)}`));
      wrapper.appendChild(info);
      wrapper.appendChild(elem('b',null,money(row.subtotal)));
      const remove=document.createElement('form');remove.method='post';remove.action='/ventas/quitar';
      for(const [name,value] of [['csrf',csrf],['pid',row.product_id]]){
        const input=document.createElement('input');input.type='hidden';input.name=name;input.value=String(value);remove.appendChild(input);
      }
      const button=elem('button','trash','✕');button.type='submit';button.title='Quitar';
      remove.appendChild(button);wrapper.appendChild(remove);list.appendChild(wrapper);
    }
    count.textContent=`${data.distinct} renglones`;
    total.textContent=money(data.total);
    confirm.disabled=data.distinct===0;
  };
  const setStatus=(message,ok)=>{
    status.textContent=message;
    status.classList.toggle('scan-error',!ok);
    status.classList.toggle('scan-success',ok);
    beep(ok);
  };
  async function send(code){
    const body=new URLSearchParams({csrf,barcode:code});
    try {
      const resp=await fetch(form.action,{method:'POST',body,credentials:'same-origin',
        headers:{'Accept':'application/json'}});
      if(resp.redirected || !resp.headers.get('content-type')?.includes('application/json'))
        throw new Error('Tu sesión venció. Actualizá la página e ingresá de nuevo.');
      const data=await resp.json();
      if(!resp.ok || !data.ok)throw new Error(data.error||'No se pudo agregar el producto.');
      renderCart(data);
      setStatus(`✓ ${data.name} (${data.sku}) · ${data.quantity} en el carrito`,true);
    }catch(err){setStatus(`✕ ${err.message||'Error de conexión.'}`,false)}
    finally{
      // Keep scanner focus but don't steal it from manual price/customer inputs.
      if(document.activeElement===document.body || document.activeElement===codeInput)codeInput.focus();
    }
  }
  form.addEventListener('submit',event=>{
    event.preventDefault();
    const code=codeInput.value.trim();
    if(!code){status.textContent='Ingresá un código para buscar.';codeInput.focus();return}
    codeInput.value='';
    pending=pending.then(()=>send(code)); // Queue rapid consecutive scans in order.
    codeInput.focus();
  });


  // Fast product lookup by LEF SKU, EAN, supplier code or description.
  const searchInput=document.getElementById('posSearchInput');
  const searchResults=document.getElementById('posSearchResults');
  const searchHelp=document.getElementById('posSearchHelp');
  if(searchInput && searchResults && searchHelp){
    let searchTimer,activeSearch=null,requestId=0;
    const searchMessage=(text,kind='')=>{
      searchResults.replaceChildren();
      const notice=elem('p','pos-search-empty '+kind,text);
      searchResults.appendChild(notice);
    };
    const doSearch=async()=>{
      const query=searchInput.value.trim();
      ++requestId;const id=requestId;
      if(activeSearch)activeSearch.abort();
      if(query.length<2){searchMessage('Escribí un código o descripción para ver resultados.');searchHelp.textContent='Ingresá 2 o más caracteres.';return;}
      activeSearch=new AbortController();
      searchMessage('Buscando en el catálogo…');
      try{
        const resp=await fetch(`/ventas/buscar?q=${encodeURIComponent(query)}`,{signal:activeSearch.signal,credentials:'same-origin',headers:{'Accept':'application/json'}});
        if(resp.redirected||!resp.headers.get('content-type')?.includes('application/json'))throw Error('Tu sesión venció. Actualizá la página.');
        if(!resp.ok)throw Error('No se pudo consultar el catálogo.');
        const data=await resp.json();
        if(id!==requestId)return;
        searchResults.replaceChildren();
        searchHelp.textContent=`${data.results.length} producto(s) encontrado(s) · máximo 12 resultados por búsqueda.`;
        if(!data.results.length){searchMessage(data.message||'No se encontraron productos.');return;}
        for(const p of data.results){
          const row=elem('div','pos-result');
          const info=elem('div','pos-result-detail');
          info.appendChild(elem('strong',null,p.name));
          const codes=elem('small','pos-result-codes',p.sku+(p.ean?' · EAN '+p.ean:''));
          info.appendChild(codes);
          if(p.supplier_codes.length){
            const refs=elem('small','pos-result-codes',p.supplier_codes.map(s=>`${s.supplier}: ${s.code}`).join(' · '));
            info.appendChild(refs);
          }
          row.appendChild(info);
          const numbers=elem('div','pos-result-numbers');
          numbers.appendChild(elem('b',null,p.price!==null?money(p.price):'Sin precio'));
          numbers.appendChild(elem('small',p.stock>p.in_cart?'pos-stock-good':'pos-stock-empty',
            `Stock: ${p.stock} · Carrito: ${p.in_cart}`));
          row.appendChild(numbers);
          const add=elem('button','button primary pos-result-add','+ Agregar');
          add.type='button';
          add.disabled=p.stock<=p.in_cart||p.price===null;
          add.title=p.price===null?'Cargá un costo en la ficha o ingresá el precio manualmente':
            p.stock<=p.in_cart?'Sin stock disponible para agregar':'Agregar una unidad al carrito';
          add.addEventListener('click',()=>{
            add.disabled=true;
            pending=pending.then(async()=>{
            try{
              const body=new URLSearchParams({csrf,pid:String(p.id)});
              const resp=await fetch('/ventas/seleccionar',{method:'POST',body,credentials:'same-origin',headers:{Accept:'application/json'}});
              if(resp.redirected||!resp.headers.get('content-type')?.includes('application/json'))throw Error('Tu sesión venció. Actualizá la página.');
              const data=await resp.json();
              if(!resp.ok||!data.ok)throw Error(data.error||'No se pudo agregar.');
              renderCart(data);
              setStatus(`✓ ${data.name} agregado desde la búsqueda`,true);
              searchHelp.textContent=`✓ ${data.name} agregado al carrito.`;
              // Refresh stock/cart quantities; don't steal focus from the search box.
              await doSearch();
            }catch(e){
              searchHelp.textContent='✕ '+(e.message||'Error al agregar producto.');
              beep(false);
              add.disabled=false;
            }
            });
          });
          row.appendChild(add);
          searchResults.appendChild(row);
        }
      }catch(e){
        if(e.name==='AbortError')return;
        if(id===requestId)searchMessage(e.message||'Error de conexión.','pos-search-error');
      }
    };
    searchInput.addEventListener('input',()=>{
      clearTimeout(searchTimer);
      ++requestId;
      if(activeSearch)activeSearch.abort();
      searchMessage('Buscando en el catálogo…');
      searchTimer=setTimeout(doSearch,220);
    });
    searchInput.addEventListener('keydown',e=>{
      if(e.key==='Enter'){
        e.preventDefault();clearTimeout(searchTimer);
        doSearch();
      }
    });
    searchMessage('Buscá el código de un producto para empezar.');
  }

})();
