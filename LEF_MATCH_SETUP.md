# LEF Match — demostración en el mismo servicio
Vista /match/ con login propio, cuatro pantallas y administración. Conserva el ERP original.
La demostración queda desactivada (503) sin variables de entorno específicas.
Configurar exclusivamente en el entorno del servicio:
- LEF_MATCH_DATABASE_URL: conexión de rama Neon de prueba (nunca DATABASE_URL productiva).
- LEF_MATCH_DB_HOST: host exacto de dicha conexión.
- LEF_MATCH_PASSWORD: contraseña exclusiva de cliente de prueba (12 caracteres o más).
- LEF_MATCH_ADMIN_PASSWORD: contraseña exclusiva de administrador para subir el catálogo privado.
Aplicar lef_match_schema.sql solamente en la rama de prueba autorizada.
La ruta /match/cargar-catalogo acepta un JSON consolidado privado, sin subir listas comerciales a GitHub.
No usar la demo para ventas oficiales. El SKU demo conserva precio de lista por fuente y el usuario debe verificar equivalencia técnica; no se fusionan por similitud de código entre marcas. Los datos de pruebas son ficticios, excepto los catálogos y precios de lista suministrados.
