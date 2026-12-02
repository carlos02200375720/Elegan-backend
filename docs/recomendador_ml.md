# Recomendador ML de Elegan

## Objetivo y alcance actual

El recomendador combina señales individuales de cada usuario/visitante con métricas comerciales globales y modelos de ranking. No debe confundirse la personalización de las secciones de recomendación con la personalización de todo el catálogo.

El feed paginado de Inicio y Catálogo ahora consume `GET /api/movil/products/personalized`, que construye candidatos, aplica afinidad individual, reordena con los modelos disponibles y pagina el ranking resultante. La búsqueda se filtra en el backend y utiliza un índice de texto de productos. Android no guarda las listas personalizadas en la tabla global de Room: así evita que la selección de un cliente se reutilice accidentalmente para otro. Los carruseles de Inicio, Catálogo y Detalle también consultan los endpoints personalizados existentes.

La vinculación de visitantes es aislada por cuenta: el backend solo incorpora el perfil anónimo a la cuenta que lo vinculó y nunca mezcla señales de un visitante asociado a otra cuenta. Los visitantes deben enviar un `visitorId` estable; las cuentas autenticadas envían el JWT y también el `visitorId` para poder vincular la actividad previa a la cuenta. El feed no cae silenciosamente al catálogo popular cuando falta identidad: devuelve `RECOMMENDATION_IDENTITY_REQUIRED`. Si no hay conexión, la app no sustituye el feed por una lista global que no fue seleccionada para ese cliente. Al regresar a Inicio o Catálogo, Android invalida el ranking y solicita una nueva selección con el perfil actualizado. Las impresiones se registran cuando los productos entran en la ventana visible, no simplemente al descargar la página.

La proyección individual incluye clics, incorporación y retirada del carrito, visitas a categorías, impresiones y compras verificadas, con pesos y decaimiento temporal. Las búsquedas se filtran en el servidor y el ranking de resultados también utiliza la afinidad individual.

## Componentes

- `learning_events`: señales de Android con `eventId` único.
- `learning_identity_links`: vincula el hash de un visitante con una cuenta cuando Android envía el mismo `visitorId` en una sesión autenticada. Un hash ya vinculado a otra cuenta se rechaza.
- `orders`: fuente comercial autoritativa. Solo se etiquetan como compra las transferencias verificadas y los pedidos contra entrega entregados.
- `ml_user_interest_signals` y `ml_user_interest_profiles`: proyecciones individuales, idempotentes y con decaimiento temporal de señales.
- `ml_recommendation_models` y `ml_conversion_models`: versiones, pesos y métricas de los modelos de ranking/interés y conversión.
- `ml_recommendation_monitoring`: métricas agregadas de inferencia y diversidad; no almacena identificadores de clientes.

## Preparación y etiquetas

El dataset se construye bajo demanda, con lectura limitada y orden temporal. Los positivos del modelo de interés se construyen combinando clics en recomendaciones y las colecciones comerciales existentes `likes`, `guardadas`, `publication_shares`, `cart` y `product_views`; las compras verificadas se agregan desde `orders`. Las impresiones de recomendaciones maduras sin clic asociado se usan como negativos débiles. No se convierten las búsquedas, vistas generales ni impresiones de catálogo en negativos.

La atribución de conversión utiliza `recommendationRequestId` e `impressionId` para correlacionar exposición, clic, incorporación al carrito y compra. Android genera y conserva esos identificadores en la cola Room/WorkManager; el backend los valida y los usa para construir la cadena de atribución. La compra solo se acepta desde el registro comercial verificado del backend, nunca desde un evento de compra declarado por el dispositivo.

Se deduplican eventos por `eventId` y compras por pedido/producto. Se descartan eventos sin identidad o sin producto existente. Los visitantes se unen a cuentas mediante el hash de identidad, sin guardar el `visitorId` original en MongoDB.

## Entrenamiento

El entrenamiento no corre en el arranque de FastAPI ni bloquea las peticiones. Ejecuta el proceso como una tarea operativa separada mediante el Cloud Run Job centralizado `elegan-ml-training`.

El modelo de interés exige al menos 20 ejemplos de cada clase, corte temporal válido y superar la barrera mínima de evaluación. El modelo de conversión aplica controles más estrictos de atribución, cobertura de características, volumen de positivos/negativos y mejora frente al baseline. Una ejecución exitosa del Job no significa necesariamente que se haya publicado un modelo: puede terminar correctamente con resultado `not_published` cuando los datos no alcanzan los requisitos.

## Inferencia y respaldo

Las rutas actuales de recomendaciones mantienen la generación de candidatos y filtros de disponibilidad. La selección híbrida combina ventas verificadas, interacción global, afinidad individual por categoría/producto, historial y precio de referencia. Si hay modelos activos válidos, estos reordenan los candidatos ya seleccionados; si no hay un modelo utilizable, se conserva el ranking híbrido.

La respuesta informa `strategy`, `rankingAlgorithm` y las versiones de modelo que realmente se aplicaron. La personalización depende de que Android envíe el JWT del usuario autenticado y/o el `visitorId` estable de la instalación.

## Monitoreo

- `GET /api/admin/ml/status`: versiones activas, métricas de evaluación, feedback agregado por versión y disponibilidad del modelo de conversión.
- `GET /api/admin/ml/diagnostics`: volumen de eventos, perfiles individuales, cola de proyección, ingestión, inferencia, uso de modelos y ejecuciones de entrenamiento.
- `GET /api/admin/ml/attribution-audit`: auditoría agregada de atribución.

El ratio agregado de clics es una señal operativa; no debe interpretarse como mejora causal de conversión sin un experimento controlado. También se deben evaluar cobertura, diversidad por usuario, novedad, latencia y resultados comerciales.

## Requisitos para considerar completo el sistema

1. Mantener el envío de `recommendation_impression` cuando el producto realmente entra en pantalla y `recommendation_click` al abrirlo, conservando `sessionId`, `productId`, `placement`, `modelVersion`, `recommendationRequestId` e `impressionId`. El `eventId` debe permanecer igual en los reintentos de Room/WorkManager.
2. Mantener el mismo `visitorId` en solicitudes anónimas y autenticadas para vincular la navegación anterior a la cuenta.
3. Verificar en CI y en producción el nuevo feed paginado personalizado, la identidad del visitante y la atribución de impresiones/clics de las páginas.
4. Ejecutar el entrenamiento con datos reales y verificar por separado si cada modelo se publicó o quedó en `not_published`.
5. Validar en producción métricas reales de inferencia, cola de eventos, proyección de perfiles, atribución, diversidad y rendimiento bajo carga representativa.
6. Medir la latencia y el comportamiento de paginación cuando las preferencias cambian entre páginas. El ranking se recalcula en cada petición; no es una sesión congelada ni una garantía de orden idéntico si el perfil cambia durante el scroll.

El feed de Inicio y Catálogo ya solicita productos mediante selección individual del backend. Esto no significa que la calidad comercial del ranking esté demostrada: requiere datos reales, evaluación de conversión y pruebas de carga. Los productos que el cliente ya eligió explícitamente (carrito, pedidos y guardados) no son recomendaciones y conservan su comportamiento propio.
