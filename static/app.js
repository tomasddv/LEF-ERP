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
