# Recomendador ML de Elegan

## Componentes

- `learning_events`: señales de Android con `eventId` único. El backend valida los productos y no acepta compras notificadas por el dispositivo.
- `learning_identity_links`: vincula el hash de un visitante con una cuenta cuando Android envía el mismo `visitorId` en una sesión autenticada. Un hash ya vinculado a otra cuenta se rechaza.
- `orders`: fuente comercial autoritativa. Solo se etiquetan como compra las transferencias verificadas y los pedidos contra entrega entregados.
- `ml_recommendation_models`: guarda el modelo activo, sus pesos, versión, fecha, tamaño del conjunto y métricas de evaluación.
- `ml_recommendation_monitoring`: métricas agregadas diarias de inferencia y diversidad. No almacena identificadores de clientes.

## Preparación y etiquetas

El dataset se construye bajo demanda, con lectura limitada y orden temporal. Los positivos se construyen combinando clics en recomendaciones y las colecciones comerciales existentes `likes`, `guardadas`, `publication_shares`, `cart` y `product_views`; las compras verificadas se agregan desde `orders`. Las impresiones de recomendaciones sin una acción positiva en la misma sesión/producto se usan como negativos débiles. No se convierten las búsquedas, vistas generales ni impresiones de catálogo en negativos.

Se deduplican eventos por `eventId` y compras por pedido/producto. Se descartan eventos sin identidad o sin producto existente. Los visitantes se unen a cuentas mediante el hash de identidad, sin guardar el `visitorId` original en MongoDB.

## Entrenamiento

El entrenamiento no corre en el arranque de FastAPI ni bloquea las peticiones. Ejecuta el proceso como una tarea operativa separada (por ejemplo, un Cloud Run Job):

```bash
python scripts/entrenar_recomendador_ml.py
```

Necesita `MONGODB_URI` y `MONGODB_DATABASE`. El proceso crea un corte temporal 80/20, entrena una regresión logística ligera en Python estándar y calcula accuracy, precision, recall, cobertura de productos respecto al catálogo activo y diversidad de categorías. No publica el modelo si faltan al menos 20 ejemplos de cada clase, si el corte temporal no contiene ambas clases o si no supera la barrera mínima de evaluación. Una publicación reemplaza atómicamente el documento activo; la versión anterior deja de servirse.

No se requiere Redis, un servicio adicional ni una dependencia de ML pesada para esta primera versión. El entrenamiento debe ejecutarse fuera de las instancias HTTP y en horario de baja carga.

## Inferencia y respaldo

Las rutas actuales de recomendaciones mantienen su generación de candidatos y filtros de disponibilidad. Si hay un modelo activo válido, sus probabilidades reordenan los candidatos ya seleccionados. Si no hay modelo, o el documento no contiene los pesos esperados, se conserva el orden híbrido actual. La respuesta informa `rankingAlgorithm` y `modelVersion` cuando corresponda.

## Monitoreo

La ruta administrativa `GET /api/admin/ml/status` muestra la versión activa, métricas del holdout y agregados diarios. Requiere autenticación administrativa. La métrica `categorySlots` permite observar diversidad agregada, pero no reemplaza una evaluación offline completa de cobertura, diversidad por usuario, novedad y calidad de negocio.

## Requisitos para activar entrenamiento real

1. Android debe enviar `recommendation_impression` para cada producto realmente mostrado y `recommendation_click` cuando el usuario lo abra, con `sessionId`, `productId`, `placement` y el `modelVersion` devuelto por la API. El `eventId` debe permanecer igual en los reintentos de la cola Room/WorkManager. El backend registra conteos agregados de impresiones y clics por versión; `observedClickRatio` es una señal operativa, no un CTR causal, porque el contrato actual todavía no correlaciona cada clic con un identificador único de impresión.
2. Android debe incluir `visitorId` también en solicitudes autenticadas para vincular la navegación anónima anterior. Al eliminar una cuenta, también se borran sus eventos y los eventos anónimos vinculados a los hashes de visitante de esa cuenta.
3. Debe ejecutarse el entrenamiento con datos reales y revisar el endpoint administrativo antes de considerar el modelo apto.
4. El reentrenamiento periódico se programa como Cloud Run Job/Cloud Scheduler solo después de observar volumen y calidad suficientes. No se activa automáticamente en cada instancia web.

La primera versión implementa un clasificador de ranking. No promete precisión de producción con datos escasos: hasta que existan suficientes impresiones/clics y resultados comerciales verificados, el recomendador híbrido seguirá siendo la ruta segura.
