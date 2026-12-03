import hmac
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
import jwt
from fastapi import HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pymongo.collection import Collection

from backend.configuracion import settings

EMISOR = "elegan-movil-api"
AUDIENCIA_MOVIL = "elegan-android"
AUDIENCIA_ADMIN = "elegan-admin"
PASSWORD_HASHER = PasswordHasher()
PATRON_CORREO = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def colecciones(db: Any) -> tuple[Collection, Collection]:
    return db["usuarios"], db["super-admins"]


def correo_normalizado(email: str) -> str:
    return email.strip().lower()


def validar_configuracion_jwt() -> str:
    secret = settings.jwt_secret
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="AUTH_NOT_CONFIGURED")
    return secret


def crear_token(user: dict, cliente: str) -> str:
    secret = validar_configuracion_jwt()
    audience = AUDIENCIA_ADMIN if cliente == "admin" else AUDIENCIA_MOVIL
    ahora = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["_id"]),
        "role": user.get("role", "customer"),
        "iss": EMISOR,
        "aud": audience,
        # 0 conserva compatibilidad con JWT emitidos antes de introducir versionado.
        "sv": int(user.get("sessionVersion", 0)),
        "iat": ahora,
        "exp": ahora + timedelta(days=7),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def usuario_publico(user: dict) -> dict:
    result = {
        "id": str(user.get("_id", "")),
        "email": user.get("email"),
        "name": user.get("name", ""),
        "role": user.get("role", "customer"),
        "provider": user.get("provider", "password"),
        "createdAt": user.get("createdAt"),
    }
    if result["role"] in ("admin", "superadmin"):
        result["photoUrl"] = user.get("photoUrl", "")
        result["permissions"] = user.get("permissions", ["all"])
    else:
        result["sharedPublications"] = user.get("sharedPublications", [])
    return result


def buscar_usuario(db: Any, user_id: str) -> dict | None:
    users, admins = colecciones(db)
    return users.find_one({"_id": user_id}) or admins.find_one({"_id": user_id})


def verificar_token(token: str, db: Any, cliente: str | None = None) -> dict:
    try:
        payload = jwt.decode(
            token,
            validar_configuracion_jwt(),
            algorithms=["HS256"],
            issuer=EMISOR,
            audience=[AUDIENCIA_MOVIL, AUDIENCIA_ADMIN],
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="SESSION_EXPIRED")
    except (jwt.InvalidTokenError, HTTPException):
        raise HTTPException(status_code=401, detail="INVALID_SESSION")

    if cliente == "admin" and payload.get("aud") != AUDIENCIA_ADMIN:
        raise HTTPException(status_code=403, detail="ADMIN_SESSION_REQUIRED")
    if cliente == "movil" and payload.get("aud") != AUDIENCIA_MOVIL:
        raise HTTPException(status_code=403, detail="MOBILE_SESSION_REQUIRED")

    user = buscar_usuario(db, str(payload["sub"]))
    if not user:
        raise HTTPException(status_code=401, detail="USER_NOT_FOUND")
    if user.get("isActive") is False:
        raise HTTPException(status_code=403, detail="ACCOUNT_DISABLED")
    if user.get("role") != payload.get("role"):
        raise HTTPException(status_code=401, detail="INVALID_SESSION")

    try:
        version_token = int(payload.get("sv", 0))
        version_actual = int(user.get("sessionVersion", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="INVALID_SESSION")
    if version_token != version_actual:
        raise HTTPException(status_code=401, detail="SESSION_REVOKED")
    return user


def invalidar_sesiones_usuario(db: Any, user: dict) -> None:
    """Invalida todos los JWT de la cuenta incrementando su versión de sesión."""
    role = user.get("role")
    collection_name = "super-admins" if role in ("admin", "superadmin") else "usuarios"
    result = db[collection_name].update_one(
        {"_id": user["_id"]},
        {"$inc": {"sessionVersion": 1}, "$set": {"updatedAt": datetime.now(timezone.utc)}},
    )
    if result.matched_count != 1:
        raise HTTPException(status_code=401, detail="USER_NOT_FOUND")


def validar_acceso_admin(user: dict) -> None:
    if user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(status_code=403, detail="ADMIN_REQUIRED")


def hash_contrasena(password: str) -> str:
    # Argon2id procesa la contraseña completa, sin el límite de 72 bytes de bcrypt.
    return PASSWORD_HASHER.hash(password)


def verificar_contrasena(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    try:
        return PASSWORD_HASHER.verify(password_hash, password)
    except (VerificationError, InvalidHashError, TypeError, ValueError):
        return False


def inicializar_super_admin(db: Any) -> None:
    """Crea o completa la cuenta superadmin usando la configuración del servicio."""
    email = correo_normalizado(settings.super_admin_email) if settings.super_admin_email else ""
    password = settings.super_admin_password

    # Mantiene el inicio de sesión Google existente si aún no se configuró contraseña.
    if not password:
        return
    if not email:
        raise RuntimeError(
            "SUPER_ADMIN_EMAIL es obligatorio cuando se configura SUPER_ADMIN_PASSWORD."
        )
    if not PATRON_CORREO.match(email):
        raise RuntimeError("SUPER_ADMIN_EMAIL no contiene un correo válido.")
    if len(password) < 8 or len(password) > 128:
        raise RuntimeError("SUPER_ADMIN_PASSWORD debe tener entre 8 y 128 caracteres.")

    admins = db["super-admins"]
    admins.create_index(
        [("email", 1)],
        unique=True,
        name="idx_super_admins_email_unique",
    )

    admin = admins.find_one({"email": email})
    ahora = datetime.now(timezone.utc)

    if admin is None:
        admin = {
            "_id": str(uuid.uuid4()),
            "email": email,
            "name": "elegan",
            "passwordHash": hash_contrasena(password),
            "role": "superadmin",
            "provider": "password",
            "permissions": ["all"],
            "isActive": True,
            "createdAt": ahora,
            "updatedAt": ahora,
        }
        try:
            admins.insert_one(admin)
        except Exception as error:
            # Si otra instancia creó la misma cuenta al mismo tiempo, reutilizarla.
            if getattr(error, "code", None) != 11000:
                raise
        return

    cambios = {"role": "superadmin", "updatedAt": ahora}
    if not admin.get("passwordHash"):
        cambios["passwordHash"] = hash_contrasena(password)
    if not admin.get("permissions"):
        cambios["permissions"] = ["all"]
    if "isActive" not in admin:
        cambios["isActive"] = True

    # La contraseña existente nunca se reemplaza por la variable de entorno.
    admins.update_one({"_id": admin["_id"]}, {"$set": cambios})


def registrar_cliente(db: Any, email: str, password: str, name: str, cliente: str) -> dict:
    if cliente == "admin":
        raise HTTPException(status_code=403, detail="ADMIN_REGISTRATION_DISABLED")
    email = correo_normalizado(email)
    if not PATRON_CORREO.match(email):
        raise HTTPException(status_code=400, detail="INVALID_EMAIL")
    if len(password) < 8 or len(password) > 128:
        raise HTTPException(status_code=400, detail="PASSWORD_REQUIREMENTS")
    name = name.strip()
    if not name or len(name) > 100:
        raise HTTPException(status_code=400, detail="INVALID_NAME")

    users, admins = colecciones(db)
    if admins.find_one({"email": email}) or users.find_one({"email": email}):
        raise HTTPException(status_code=409, detail="EMAIL_ALREADY_REGISTERED")

    now = datetime.now(timezone.utc)
    user = {
        "_id": str(uuid.uuid4()),
        "email": email,
        "name": name,
        "passwordHash": hash_contrasena(password),
        "role": "customer",
        "provider": "password",
        "sharedPublications": [],
        "createdAt": now,
        "updatedAt": now,
    }
    try:
        users.insert_one(user)
    except Exception as error:
        if getattr(error, "code", None) == 11000:
            raise HTTPException(status_code=409, detail="EMAIL_ALREADY_REGISTERED")
        raise
    return user


def iniciar_sesion(db: Any, email: str, password: str, cliente: str) -> dict:
    email = correo_normalizado(email)
    users, admins = colecciones(db)
    user = admins.find_one({"email": email}) or users.find_one({"email": email})
    if not user or not verificar_contrasena(password, user.get("passwordHash")):
        raise HTTPException(status_code=401, detail="INVALID_CREDENTIALS")
    if user.get("isActive") is False:
        raise HTTPException(status_code=403, detail="ACCOUNT_DISABLED")
    if cliente == "admin":
        validar_acceso_admin(user)
    return user


def iniciar_sesion_google(db: Any, id_token: str, cliente: str) -> dict:
    if not settings.google_web_client_id:
        raise HTTPException(status_code=503, detail="GOOGLE_SIGN_IN_NOT_CONFIGURED")
    try:
        payload = google_id_token.verify_oauth2_token(
            id_token, google_requests.Request(), settings.google_web_client_id
        )
    except Exception:
        raise HTTPException(status_code=401, detail="GOOGLE_AUTH_FAILED")

    google_sub = payload.get("sub")
    email = correo_normalizado(str(payload.get("email", "")))
    if not google_sub or not email or payload.get("email_verified") is not True:
        raise HTTPException(status_code=401, detail="INVALID_GOOGLE_IDENTITY")

    users, admins = colecciones(db)
    admin_email = correo_normalizado(settings.super_admin_email) if settings.super_admin_email else ""
    es_superadmin = bool(admin_email) and hmac.compare_digest(email, admin_email)

    if es_superadmin:
        admin = admins.find_one({"googleSub": google_sub}) or admins.find_one({"email": email})
        now = datetime.now(timezone.utc)
        if admin:
            if admin.get("isActive") is False:
                raise HTTPException(status_code=403, detail="ACCOUNT_DISABLED")
            update = {
                "googleSub": google_sub,
                "email": email,
                "photoUrl": payload.get("picture") or admin.get("photoUrl", ""),
                "updatedAt": now,
            }
            admins.update_one({"_id": admin["_id"]}, {"$set": update})
            admin.update(update)
        else:
            admin = {
                "_id": str(uuid.uuid4()),
                "email": email,
                "name": payload.get("name") or "Super Administrador",
                "photoUrl": payload.get("picture", ""),
                "googleSub": google_sub,
                "role": "superadmin",
                "provider": "google",
                "permissions": ["all"],
                "isActive": True,
                "createdAt": now,
                "updatedAt": now,
            }
            admins.insert_one(admin)
        # No se borra ni mueve ningún documento de users durante el acceso.
        return admin

    if cliente == "admin":
        raise HTTPException(status_code=403, detail="ADMIN_REQUIRED")

    user = users.find_one({"email": email})
    if user:
        if user.get("isActive") is False:
            raise HTTPException(status_code=403, detail="ACCOUNT_DISABLED")
        users.update_one({"_id": user["_id"]}, {"$set": {"updatedAt": datetime.now(timezone.utc)}})
    else:
        now = datetime.now(timezone.utc)
        user = {
            "_id": str(uuid.uuid4()),
            "email": email,
            "name": payload.get("name", ""),
            "role": "customer",
            "provider": "google",
            "sharedPublications": [],
            "createdAt": now,
            "updatedAt": now,
        }
        try:
            users.insert_one(user)
        except Exception as error:
            if getattr(error, "code", None) == 11000:
                user = users.find_one({"email": email})
            else:
                raise
    return user
