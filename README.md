# LEF ERP 2.3 — Render Free (512 MB RAM)

Sistema web liviano para proveedores, listas de precio, comparación de costos, catálogo interno, inventario, punto de venta con **comprobantes internos**, códigos de barras y reposición según ventas. **No emite comprobantes fiscales ante ARCA.**

## Nuevo en LEF 2.3 — Buscador de códigos en el facturador

En **Ventas**, debajo del lector, aparece **Buscador de productos**. Escribí al menos dos caracteres de un código LEF, EAN, código de cualquier proveedor o descripción. La lista se actualiza mientras escribís y muestra hasta 12 resultados ordenados por relevancia, con stock, referencias y precio sugerido. Tocá **+ Agregar** (o Enter para el primer artículo disponible) y se suma una unidad al carrito. No se finaliza la venta hasta presionar **Confirmar venta y descontar stock**.

Se preservan las funciones de LEF 2.2: lector USB/Bluetooth, precio manual previamente editado, validación de existencias, etiquetado Code128, costos, reposición y personalización. No hay migraciones de base de datos ni dependencias nuevas. El buscador hace consultas limitadas en SQL para mantener bajo el consumo de RAM en Render Free.

## LEF 2.2 — Escaneo de códigos de barras en Ventas

Conectá un lector **USB o Bluetooth en modo teclado/HID** que lea Code128 y EAN/UPC. En el menú **Ventas → Caja rápida · Lector de códigos**, enfocá el campo y escaneá el código (o escribilo manualmente y presioná Enter). Cada lectura agrega **una unidad** al carrito sin descontar stock hasta confirmar la venta. Si pasás el mismo código otra vez, acumula la cantidad y mantiene un precio editado manualmente. La pantalla se actualiza sin recargarse y reproduce una señal sonora breve cuando el navegador lo permite.

- Acepta **EAN/UPC de fábrica** guardado en la ficha del producto y **código interno de LEF** (ejemplo: `PRD-000001`, etiqueta Code128). Los ceros iniciales se conservan.
- Código inexistente, ambiguo entre productos, sin costo/precio calculado o sin stock: **mensaje de error**, no se incorpora la unidad.
- Hasta **18 artículos diferentes por comprobante** y sin exceder stock disponible. La venta se confirma por separado con **Confirmar venta y descontar stock**.
- Para un artículo sin precio de proveedor, primero cargá el costo o agregalo **manualmente** con el precio.
- El lector necesita configurarse para **enviar Enter al finalizar** cada lectura. No requiere drivers especiales ni integración con cámara; la interfaz también admite tipeo manual.
- No cambia la estructura de PostgreSQL, no requiere migración ni nuevas librerías y mantiene la compatibilidad con Render Free.

## Qué incluye

| Módulo | Funciones |
|---|---|
| Personalización | Fondo, fuente de toda la interfaz, texto, color de acento y tres colores de gráficos configurables; guardado en PostgreSQL, con vista previa |
| Dashboard | Total vendido últimos 30 días, cantidad de productos, valoración del inventario al **menor costo de reposición conocido**, alertas y movimientos recientes |
| Productos | SKU y Code128 automáticos, margen sobre venta o recargo sobre costo, categoría, EAN opcional, stock mínimo, cobertura y seguridad |
| Proveedores | Alta y edición, datos de contacto, días de entrega y flete sugerido por unidad |
| Ofertas | Varios proveedores por producto; códigos externos propios; costo de paquete, tamaño de empaque, flete, extras |
| Comparador | Precio mínimo/máximo **sugerido** por SKU interno: incluye costos puestos en depósito y margen configurado |
| Inventario | Entradas, devoluciones, ajustes; no permite salidas que dejen stock negativo |
| Punto de venta | Carrito por sesión, validación de cantidades, descuentos de stock atómicos, comprobante interno para imprimir o guardar PDF |
| Reposición | Promedio de ventas de 90 días, stock mínimo, entrega, días de seguridad y cobertura |
| Importador | CSV, XLSX, PDF con texto, revisión manual y vinculación explícita de artículos equivalentes |
| Códigos de barras | Etiqueta imprimible Code128, sin servicios externos |
| Resguardos | Descarga CSV de productos y exportación JSON de las tablas con transmisión por partes |

### Fórmulas

```text
costo_neto_unitario = costo_por_paquete / unidades_por_paquete + flete_unitario + extras_unitarios
precio_con_margen_sobre_venta = costo_neto_unitario / (1 - margen_pct / 100)
precio_con_recargo_sobre_costo = costo_neto_unitario * (1 + recargo_pct / 100)
venta_mensual_estimada = ventas_últimos_90_días / 3
punto_de_pedido = MAX(mínimo_manual, TECHO(venta_diaria * (plazo_entrega + días_seguridad)))
objetivo = MAX(punto_de_pedido, TECHO(venta_diaria * (plazo_entrega + días_seguridad + días_cobertura)))
pedido = MAX(0, objetivo - stock_actual) solo cuando stock_actual <= punto_de_pedido
```

El precio **sugerido** es calculado, no el precio fiscal ni el precio obligatorio de venta. Por ejemplo, costo $1.000, flete $50, margen sobre venta 30% → sugerido **$1.500**. Si el costo es $1.400 y flete $0 → **$2.000**. Este porcentaje difiere de un recargo del 30% sobre costo.

## Personalizar LEF

Abrí el menú **Personalización**. Podés elegir una paleta preestablecida o definir con el selector de color: **fondo**, **color de texto**, **color de acento** y **3 colores para los gráficos**. La **tipografía** se elige entre cinco opciones. La vista previa se actualiza sin guardar; el botón **Guardar diseño** conserva los valores en la tabla `appearance` de PostgreSQL y los aplica a todos los usuarios que compartan el ERP. **Restaurar valores iniciales** modifica el formulario pero requiere guardar. No se necesitan recursos gráficos externos, archivos pesados ni dependencias adicionales. El dashboard incorpora gráficos de ventas por mes y unidades de inventario por categoría hechos en HTML/CSS.

## Guía para Render gratis + Neon

**No deployar con SQLite a Render Free.** El sistema de archivos de Render Free es efímero: los archivos nuevos o la SQLite local se pierden al reinicio, redeploy o suspensión. Además, la PostgreSQL gratuita de Render expira a los 30 días. Usá una base PostgreSQL gratuita externa **Neon** con `DATABASE_URL`.

1. Registrate en **https://neon.com** y creá un proyecto PostgreSQL Free. Elegí una región cercana a Render, dentro de las opciones disponibles. Copiá la **connection string** completa (incluido `sslmode=require` si Neon lo proporciona). No la compartas ni subas a GitHub.
2. Creá un repositorio privado en GitHub. Descomprimí este ZIP y subí **el contenido de `LEF_ERP_Render` a la raíz del repositorio**: `main.py`, `storage.py`, `render.yaml`, `requirements.txt`, carpetas `templates`/`static`/`tests`, etc. No agregues tus catálogos PDF al repositorio: se importan desde la app.
3. En **https://dashboard.render.com**, elegí **New → Blueprint** (si está disponible en tu cuenta) y conectá el repositorio que contiene `render.yaml`. Aceptá la definición de un **Web Service → Free**.
4. Establecé estas variables en Render **Environment** (el Blueprint solicita las que tienen `sync: false`):

   | Variable | Valor |
   |---|---|
   | `APP_ENV` | `production` (ya viene en `render.yaml`) |
   | `APP_PASSWORD` | Contraseña personal **mínimo 10 caracteres**, no es `demo123` |
   | `DATABASE_URL` | URL PostgreSQL completa de Neon, incluida contraseña y `sslmode=require` |
   | `SECRET_KEY` | Generada automáticamente en `render.yaml` |
   | `PYTHON_VERSION` | `3.11.11` |

5. Deploy. El servidor ejecuta **un solo worker**: `uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1 --limit-concurrency 12`.
6. Abrí la URL `https://TU-SERVICIO.onrender.com`, iniciá sesión con `APP_PASSWORD`, agregá proveedores, cargá las listas y creá o vinculá productos.
7. Consultá `https://TU-SERVICIO.onrender.com/health` para ver estado y memoria RSS actual en MB. El valor exacto cambia según consultas y carga. Descargá periódicamente exportaciones JSON.

Si preferís crearlo manualmente como Web Service, usá:

```text
Environment: Python 3
Instance: Free
Build Command: pip install --no-cache-dir -r requirements.txt
Start Command: uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1 --limit-concurrency 12
Health Check Path: /health
```

### Límites del plan gratis (consultados en octubre 2026)

- **Render Free**: 512 MB RAM y ~0.1 CPU; 750 horas de instancia gratis por workspace/mes. Servicios inactivos se suspenden a los 15 minutos y tardan en encender al reabrirse.
- **Neon Free** (octubre 2026): almacenamiento gratuito hasta 1 GB por proyecto (la disponibilidad vigente debe confirmarse en su sitio). El cómputo de la base de datos se pausa al estar inactivo; las cuotas también tienen límites mensuales.
- El código fuente sin catálogos pesa mucho menos de 1 MB comprimido. **Tamaño del ZIP, espacio en disco y memoria RAM no son la misma métrica.**
- Prueba local de servidor: ~125 MB RSS en reposo, y una extracción de 2 páginas PDF empleó un máximo de ~137 MB RSS en otro proceso. **No se garantiza un uso fijo bajo más carga o más usuarios; probar en Render antes de operar.**
- La carga PDF lee a lo sumo **12 páginas por petición** y presenta hasta **85 referencias por lote**, para moderar el consumo de memoria.
- No es recomendable usar el plan gratuito de alojamiento para operaciones críticas sin respaldo y supervisión.

## Importar los PDF ORO y Portafich

1. Alta del proveedor en **Proveedores**.
2. En **Importar listas**, elegí PDF, XLSX o CSV, proveedor, y rango.
3. **ORO 2024/25**: el catálogo comienza en la **página 4** con códigos de artículos. Cargá de a 7–12 páginas. No trae costos: el campo queda vacío hasta recibir la lista comercial.
4. **Portafich 2023/24**: empezá en la **página 9**; hay códigos `ART ...` y descripciones por columna. No trae costos.
5. **Verificá cada fila** (en PDF un texto puede quedar incompleto por diseño o extracción). Modificá código y descripción si hace falta.
6. Si ya existe el artículo con otro código de proveedor, escribí en **SKU interno** el código `PRD-...` preexistente; **no se fusiona automáticamente** por similitud.
7. Confirmá. Las referencias ya importadas por el mismo proveedor se actualizan; **un PDF sin costo no borra los precios previamente registrados**.
8. Para cargar más páginas, cambiá **Página inicial**. Para una planilla mayor a 85 artículos, cambiá **Fila de datos inicial** a 86, 171, etc. Si tenés encabezados extra, verificá el mapeo de las columnas.

**Limitaciones de importación:** el lector PDF necesita texto real (no OCR) y reconoce heurísticamente ciertos diseños, incluyendo estos dos catálogos. No promete leer correctamente los otros 18 catálogos; todos requieren validación visual. Los `.xls` antiguos deben guardarse como `.xlsx` o `.csv`. No se almacenan imágenes de PDF ni se traen fotografías automáticamente. Por seguridad las listas se procesan por lotes y **no se guardan archivos de origen en la base**. La vista previa temporal puede perderse si Render se suspende antes de confirmarla.

## Iniciar localmente en Windows

1. Instalá **Python 3.11** y agregalo a `PATH`.
2. Descomprimí el proyecto y ejecutá `INICIAR_LOCAL.bat`.
3. Entrá a `http://127.0.0.1:8000`, clave local inicial `demo123` (solo para uso local).
4. En local los datos se guardan en `lef_local.sqlite3` junto al proyecto. Si ya existe la base de la versión anterior `nexo_local.sqlite3` en esa misma carpeta, LEF la reutiliza automáticamente para conservar los datos. Respaldá la base antes de actualizar.

También podés ejecutar desde la terminal:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

## Arquitectura y consumo

- FastAPI / Starlette con Jinja2 y CSS + JavaScript nativos. Sin Pandas, Streamlit, React, Node en producción ni librerías de gráficos pesadas.
- SQLAlchemy Core para SQLite local y PostgreSQL persistente. Pool externo máximo 2 conexiones y un worker Uvicorn.
- PyMuPDF solo se importa al leer PDF y `openpyxl` solo al leer XLSX.
- ReportLab genera SVG Code128 en el momento de imprimir la etiqueta.
- CSV y backup JSON se devuelven mediante *streaming*, para evitar grandes acumulaciones de datos en RAM.
- Frontend responsivo; las pruebas con cliente web cubren navegación, autenticación+CSRF, precios, inventario, comprobante y carga de CSV.

## Seguridad y estado del producto

**MVP funcional probado con SQLite local, con módulo de personalización y gráficos nuevos.**. PostgreSQL está configurado pero **no fue probado con una conexión real a Neon en este entorno**, ya que no tenemos tus credenciales. Antes de usarlo comercialmente, probá una operación completa en Render y verificá persistencia tras un redeploy.

Esta versión permite un **administrador con una contraseña compartida**. No hay roles/usuarios diferenciados, auditoría de cambios, reservas multi-almacén, conciliación de caja, cotizaciones de impuestos ni emisión AFIP/ARCA con CAE. Las exportaciones JSON son respaldos de datos y **no cuentan todavía con restauración automática desde la interfaz**. Es una base para desarrollar un ERP más completo, no un sistema fiscal homologado.

## Pruebas rápidas

```bash
python -m pytest tests/test_e2e.py -q
```

La prueba usa una base SQLite temporal y no modifica los datos reales. En `/health` se consulta la RSS actual en Linux. Para reiniciar los datos **locales** de prueba manual, detené el servidor y mové/respaldá `lef_local.sqlite3`; jamás hagas esto con la base de producción.

## Referencias de cuotas

- Render Free: https://render.com/docs/free
- Planes de cómputo Render: https://render.com/docs/compute-plans
- Neon Free, cambio a 1 GB en octubre de 2026: https://neon.com/blog/neon-free-plan-1-gb-per-project
