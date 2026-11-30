# Elegan-backend

Backend central de Elegan, desarrollado en Python con FastAPI y preparado para Google Cloud Run.

## Desarrollo local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --reload
```

En Windows PowerShell: `.venv\\Scripts\\Activate.ps1`.

## Endpoints del sistema

- `GET /`: estado básico del servicio.
- `GET /health`: comprobación básica de que la API responde.
- `/docs`: documentación OpenAPI.

## Autenticación móvil

- `POST /api/movil/auth/register`: registro de cliente por correo y contraseña.
- `POST /api/movil/auth/login`: inicio de sesión.
- `POST /api/movil/auth/google`: inicio de sesión con Google ID token.
- `GET /api/movil/auth/me`: devuelve la cuenta asociada al JWT.
- `POST /api/movil/auth/logout`: respuesta 204; el cliente descarta su JWT.

## Autenticación administrativa

- `POST /api/admin/auth/login`: inicio de sesión de cuentas con rol `admin` o `superadmin`.
- `POST /api/admin/auth/google`: inicio de sesión Google del superadministrador autorizado.
- `GET /api/admin/auth/me`: valida sesión y rol administrativo.
- `POST /api/admin/auth/logout`: respuesta 204.

El registro público solo crea documentos en `users` con rol `customer`. Las cuentas administrativas se consultan exclusivamente en `super-admins`; no se promueve un cliente automáticamente ni se elimina/mueve ningún documento entre colecciones durante el inicio de sesión.

## Variables de entorno

Configura `MONGODB_URI`, `MONGODB_DATABASE`, `JWT_SECRET` (mínimo 32 caracteres), `GOOGLE_WEB_CLIENT_ID` y `SUPER_ADMIN_EMAIL`. `GCS_BUCKET_NAME` se utiliza para multimedia pública del catálogo. Para comprobantes bancarios crea un bucket GCS separado y privado, configura `GCS_PRIVATE_BUCKET_NAME` en Cloud Run y concede a la cuenta de servicio del backend permisos `Storage Object Admin` únicamente sobre ese bucket privado. Copia `.env.example` a `.env` en desarrollo local y no subas secretos al repositorio. Para habilitar el acceso por correo y contraseña, configura `SUPER_ADMIN_PASSWORD` como secreto de Google Secret Manager y vincúlalo a Cloud Run con ese mismo nombre. Al arrancar, el backend crea el documento en `super-admins` si no existe; si existe sin `passwordHash`, agrega el hash Argon2. Si ya tiene contraseña, no la reemplaza. Si `SUPER_ADMIN_PASSWORD` está vacío, se conserva el acceso Google actual.

## Pagos

- `GET /api/movil/payments/bank-accounts`: cuentas bancarias activas disponibles para clientes autenticados.
- `POST /api/movil/payments/orders`: crea un pedido por `bank_transfer` o `cash_on_delivery`; el servidor calcula los importes y valida el cupón.
- `POST /api/movil/payments/orders/{order_id}/proof`: recibe una imagen de comprobante y la guarda en el bucket privado.
- `/api/admin/bank-accounts`: administración de cuentas bancarias.
- `PATCH /api/admin/orders/{order_id}/payment-review`: aprobar o rechazar comprobantes de transferencia.
- `GET /api/admin/orders/{order_id}/proof`: sirve el comprobante solo a sesiones administrativas.

Las transferencias quedan pendientes hasta la revisión administrativa. Los pedidos de transferencia sin comprobante vencen a las 24 horas y liberan el inventario reservado. Los pedidos contra entrega requieren la aceptación explícita del cliente.

## JWT

Los tokens duran siete días y conservan el emisor `elegan-movil-api`. Los tokens móviles usan la audiencia `elegan-android`; los administrativos usan `elegan-admin`. Las rutas protegidas vuelven a consultar la cuenta en MongoDB y verifican su estado y rol.

## MongoDB y Google Cloud Storage

MongoDB usa las colecciones existentes `users` y `super-admins`. La integración de GCS utiliza Application Default Credentials. El bucket de comprobantes debe permanecer privado (sin `allUsers` ni `allAuthenticatedUsers`); Cloud Run necesita permisos de lectura y escritura sobre ese bucket. El panel descarga cada comprobante a través de una ruta administrativa autenticada, no mediante una URL pública.

## Separación de clientes

- `/api/movil/...`: aplicación móvil.
- `/api/admin/...`: panel administrativo.

Esta implementación es la primera migración de autenticación. Debe probarse con una copia de prueba de MongoDB y credenciales OAuth configuradas antes de cambiar producción. No reemplaza todavía el backend anterior.


## Recomendador de aprendizaje automático

El backend prepara datos desde eventos idempotentes y operaciones comerciales verificadas, vincula visitantes con cuentas mediante hashes, entrena un clasificador de ranking fuera del proceso HTTP y publica versiones controladas. Las recomendaciones usan el modelo activo cuando supera las validaciones; en caso contrario mantienen el recomendador híbrido actual.

- Entrenamiento operativo: `python scripts/entrenar_recomendador_ml.py`.
- Estado administrativo: `GET /api/admin/ml/status`.
- Diseño, etiquetas, evaluación, monitoreo y requisitos de Android: [docs/recomendador_ml.md](docs/recomendador_ml.md).

El entrenamiento no se ejecuta durante el arranque ni en cada petición. Debe programarse como tarea independiente después de verificar que Android envía impresiones y clics de recomendaciones con identidad de sesión consistente.
