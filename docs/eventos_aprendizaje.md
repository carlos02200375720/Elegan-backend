# Eventos de aprendizaje de Elegan

## Objetivo

La colección `learning_events` conserva señales de navegación e interacción para preparar futuros modelos de recomendación y búsqueda. No sustituye los registros comerciales existentes.

## Endpoint móvil

`POST /api/movil/learning-events`

- Acepta lotes de 1 a 50 eventos.
- Admite sesión autenticada mediante `Authorization: Bearer <token>` o visitante mediante `visitorId`.
- Cada evento requiere un `eventId` generado por el cliente y estable durante los reintentos.
- Responde con `accepted` y `duplicates`; el índice único hace idempotentes los reintentos.
- Solo acepta tipos de interacción de cliente. No acepta eventos de pago, compra, entrega ni cambios de estado de pedidos: esos resultados deben derivarse de los registros autoritativos del backend.

## Tipos permitidos

`product_impression`, `product_view`, `search`, `category_view`, `like`, `save`, `share`, `add_to_cart`, `remove_from_cart`, `recommendation_impression`, `recommendation_click`.

Los eventos asociados a un producto requieren un `productId` que corresponda a un producto publicado y activo.

## Ejemplo

```json
{
  "visitorId": "visitor-123456789",
  "events": [
    {
      "eventId": "evt-1234567890123456",
      "eventType": "recommendation_click",
      "productId": "producto-123",
      "sessionId": "session-123456",
      "placement": "home",
      "source": "recommendation",
      "position": 2
    },
    {
      "eventId": "evt-2234567890123456",
      "eventType": "search",
      "sessionId": "session-123456",
      "placement": "search",
      "resultCount": 8,
      "queryLength": 14
    }
  ]
}
```

## Privacidad y calidad

- No enviar nombres, correos, teléfonos, direcciones, tokens, mensajes, comprobantes ni texto libre de búsqueda.
- Se registra la hora de recepción del servidor; no se confía en el reloj del dispositivo.
- Los campos adicionales se rechazan. No se aceptan tipos comerciales que un cliente pudiera falsificar. El identificador de visitante se almacena como hash SHA-256, no en texto original.
- Los eventos asociados a una cuenta se eliminan en el flujo de eliminación de cuenta.
- No se configura TTL todavía: la retención debe definirse junto con la política de privacidad antes de borrar datos automáticamente.
- Los eventos de compra y pago deben generarse desde operaciones confirmadas del backend y vincularse de forma idempotente; no se infieren de una notificación enviada por el cliente.

## Integración pendiente

El backend expone el contrato, pero la app Android debe emitir los eventos permitidos para que empiecen a llegar señales de navegación reales. Debe conservar el mismo `eventId` al reintentar un envío y nunca reportar como compra una acción que no haya confirmado el backend.
