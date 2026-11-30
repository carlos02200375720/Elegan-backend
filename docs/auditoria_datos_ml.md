# Auditoría de datos para recomendaciones ML (solo lectura)

Esta herramienta inspecciona MongoDB para evaluar si el historial de Elegan es apto para entrenar un recomendador. No forma parte del arranque de FastAPI y no se ejecuta durante los despliegues.

## Garantía de solo lectura

El script usa exclusivamente operaciones de lectura: `ping`, `list_collection_names`, `count_documents` y agregaciones `$match`/`$group`/`$unwind`.
No contiene `insert`, `update`, `delete`, `replace`, creación de índices ni comandos de escritura.
Aun así, para que la protección no dependa solamente del código, crea un usuario MongoDB separado con el rol `read` sobre la base de datos que vas a auditar. No uses la cuenta de producción con permisos de escritura.

## Configuración

Necesitas Python y las dependencias del backend (`pymongo` ya está en `requirements.txt`).

PowerShell (Windows):

```powershell
$env:MONGODB_AUDIT_URI = "mongodb+srv://USUARIO_SOLO_LECTURA:CLAVE@HOST/?retryWrites=true&w=majority"
$env:MONGODB_AUDIT_DATABASE = "NOMBRE_REAL_DE_LA_BASE"
python scripts/auditoria_datos_ml.py --output auditoria_ml.json
```

Linux/macOS:

```bash
export MONGODB_AUDIT_URI='mongodb+srv://USUARIO_SOLO_LECTURA:CLAVE@HOST/?retryWrites=true&w=majority'
export MONGODB_AUDIT_DATABASE='NOMBRE_REAL_DE_LA_BASE'
python scripts/auditoria_datos_ml.py --output auditoria_ml.json
```

No guardes la URI en el repositorio ni la pegues en conversaciones. El script no lee automáticamente `MONGODB_URI`: exige `MONGODB_AUDIT_URI` para evitar usar por accidente las credenciales habituales de la aplicación.

## Qué informa

- Conteo exacto de documentos en cada colección existente.
- Colecciones esperadas que no existen. La lista se deriva del código del backend y no significa que todas deban contener documentos desde el primer día.\n- Colecciones existentes adicionales no clasificadas, con su conteo para detectar áreas aún no perfiladas.
- Campos requeridos ausentes, nulos o vacíos.
- Fechas mínimas/máximas y valores con tipo de fecha incorrecto.
- Grupos duplicados y documentos extra para las claves de eventos, interacciones y carrito.
- Calidad de las líneas de pedido: producto, cantidad y precio.

Se revisan las colecciones encontradas en `backend/logica`, `backend/rutas` y `backend/main.py`: `products`, `orders`, `product_views`, `likes`, `guardadas`, `publication_shares`, `cart`, `recommendation_metrics`, `announcements`, `usuarios`, `super-admins`, `store_categories`, `comments`, `blocked_users`, `comment_reports`, `coupons`, `bank_accounts`, `cash_on_delivery`, `user_presence`, `supportMessages`, `media_tasks`, `recommendation_metric_locks`, `recuperacion_contrasenas`, `checkout_idempotency` y `legal_documents`.\n\nPara estas colecciones se comprueban campos y fechas definidos en el perfil de auditoría. Cualquier otra colección que exista en MongoDB también aparece con su conteo, marcada como `COUNT_ONLY_UNCLASSIFIED`, para que no quede invisible; después habrá que definir su perfil de campos según su uso real.

## Impacto y límites

Las cuentas de documentos son exactas. Los perfiles de campos y duplicados recorren los documentos de cada colección, por lo que pueden generar I/O y carga de lectura. Ejecuta la auditoría en un horario de poco tráfico. El cliente prefiere una réplica secundaria (`secondaryPreferred`), pero MongoDB puede dirigir lecturas al primario si no hay una secundaria disponible.

El límite por operación es 120 segundos por defecto. Puedes reducirlo o ampliarlo mediante `MONGODB_AUDIT_MAX_TIME_MS`.

El informe no exporta documentos ni identificadores de clientes; solo cantidades, nombres de campos y rangos de fechas. El archivo JSON se crea localmente, no en MongoDB.

**Importante:** las vistas tienen una política TTL de 60 días en el código actual. El informe describe lo que todavía existe; no puede recuperar eventos que MongoDB ya haya eliminado. La auditoría tampoco sustituye una revisión de reglas de negocio: los estados de pago y entrega deben validarse contra los registros y el flujo real antes de construir etiquetas de entrenamiento.