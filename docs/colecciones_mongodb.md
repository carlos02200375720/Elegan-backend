# Inventario de colecciones MongoDB

Este inventario se deriva de las referencias del backend en `main` (lógica, rutas, inicialización y tareas). No representa por sí solo el inventario físico de producción: MongoDB puede conservar colecciones antiguas aunque el código ya no las consulte.

## Colecciones activas referenciadas por el backend

### Núcleo de tienda y cuentas

- `products`: catálogo administrado desde el panel.
- `store_categories`: categorías de catálogo.
- `announcements`: anuncios.
- `usuarios`: cuentas de clientes.
- `super-admins`: cuentas administrativas.
- `cart`: carrito.
- `orders`: pedidos y datos comerciales que deben conservarse.
- `checkout_idempotency`: idempotencia del checkout.
- `coupons`: cupones.
- `bank_accounts`: cuentas bancarias para transferencias.
- `cash_on_delivery`: configuración de contraentrega.
- `legal_documents`: documentos legales editables.

### Interacciones, moderación y soporte

- `likes`, `guardadas`, `publication_shares`, `comments`: interacciones del catálogo.
- `comment_reports`, `blocked_users`: moderación.
- `product_views`: vistas de productos usadas por recomendaciones y analítica.
- `supportMessages`: conversaciones y mensajes de soporte.
- `supportMaintenanceLocks`: bloqueo coordinado de la migración de expiración de conversaciones.
- `user_presence`: presencia de usuarios.
- `recuperacion_contrasenas`: recuperación de contraseñas.

### Multimedia

- `media_tasks`: trabajos persistentes de procesamiento multimedia.

### Recomendaciones y aprendizaje automático

- `learning_events`: eventos de aprendizaje.
- `learning_identity_links`: vínculo controlado entre visitante y cuenta.
- `recommendation_events`: eventos comerciales para atribución de recomendaciones.
- `recommendation_metrics`: métricas agregadas de recomendaciones.
- `recommendation_metric_locks`: exclusión mutua de actualización de métricas.
- `ml_recommendation_feedback`: impresiones y clics por versión del modelo.
- `ml_recommendation_models`: versiones y modelo activo de recomendaciones.
- `ml_recommendation_monitoring`: métricas de monitoreo del recomendador.
- `ml_conversion_models`: modelo de conversión.
- `ml_training_runs`: historial de ejecuciones de entrenamiento.
- `ml_training_locks`: bloqueo de entrenamiento.
- `ml_inference_metrics`: métricas de inferencia.
- `ml_inference_model_usage`: uso por modelo.
- `ml_event_ingestion_metrics`: métricas de ingesta de eventos.
- `ml_android_queue_metrics`: métricas de la cola de Android.
- `ml_user_interest_profiles`: perfiles de interés derivados.
- `ml_user_interest_signals`: señales de interés.
- `ml_profile_projection_queue`: cola durable para proyectar señales en perfiles.

## Candidatas históricas que requieren verificación en producción

Estas denominaciones no aparecen como colecciones operativas en el código actual revisado, pero **no deben eliminarse hasta comprobar su existencia, cantidad de documentos, índices y posibles dependencias externas**:

| Colección candidata | Motivo de revisión |
|---|---|
| `supportAttachments` | Se retiró el registro auxiliar que solo se utilizaba para una limpieza de adjuntos que fue descartada. La subida y descarga privada de adjuntos sigue funcionando mediante GCS y `supportMessages`. |
| `users` | Nombre anterior; la autenticación actual utiliza `usuarios` y `super-admins`. |
| `perfiles` | Estructura heredada de perfiles; no debe confundirse con las colecciones actuales de perfiles de interés ML. |
| `payment_settings` | Configuración antigua; contraentrega utiliza `cash_on_delivery` y las cuentas de transferencia `bank_accounts`. |

La ausencia de referencias en el backend no demuestra que una colección esté vacía ni que no la consuma otro proceso o integración.

## Procedimiento obligatorio antes de borrar

1. Ejecutar la auditoría MongoDB de solo lectura y comparar el inventario físico con este documento.
2. Para cada candidata, revisar cantidad de documentos, índices, tamaños y fechas de actividad. No exportar datos personales innecesarios.
3. Buscar dependencias en los tres repositorios Elegan y en las tareas programadas existentes.
4. Crear y verificar una copia de seguridad recuperable antes de cualquier eliminación.
5. Eliminar únicamente colecciones aprobadas de forma explícita, con nombres exactos y una segunda verificación inmediatamente antes del borrado.
6. Volver a ejecutar la auditoría y las pruebas de backend.

## Límites de esta limpieza

- No se eliminan colecciones, documentos ni índices automáticamente durante el arranque de FastAPI.
- No se debe borrar una colección solo porque no esté declarada en un modelo o porque tenga cero referencias estáticas.
- Los índices se evalúan por nombre, claves, unicidad y TTL; los índices de TTL y de idempotencia requieren especial cuidado.
- El backend recorre las colecciones existentes al comprobar si un objeto multimedia todavía está referenciado. Una colección histórica puede seguir protegiendo archivos aunque no tenga rutas propias.
- La auditoría de MongoDB existente es de solo lectura. Este inventario no añade servicios ni infraestructura.
