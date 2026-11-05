from getpass import getpass
from sqlalchemy import select

from database import Base, engine, SessionLocal
from models import Usuario
from seguridad import hashear_clave

Base.metadata.create_all(engine)

with SessionLocal() as db:
    usuarios = db.scalars(select(Usuario)).all()

    if not usuarios:
        print("No hay ningún usuario creado. Ejecuta primero: python crear_admin.py")
        raise SystemExit(1)

    print("Usuarios existentes:")
    for u in usuarios:
        print(f"  - {u.username} ({u.nombre}, {u.rol}, {'activo' if u.activo else 'desactivado'})")

    username = input("\n¿A qué usuario le cambias la contraseña?: ").strip().lower()
    usuario = db.scalar(select(Usuario).where(Usuario.username == username))
    if not usuario:
        print("Ese usuario no existe.")
        raise SystemExit(1)

    clave = getpass("Nueva contraseña (mínimo 8 caracteres): ")
    clave2 = getpass("Repite la contraseña: ")
    if len(clave) < 8 or clave != clave2:
        print("Las contraseñas no coinciden o son muy cortas.")
        raise SystemExit(1)

    usuario.clave_hash = hashear_clave(clave)
    usuario.activo = True
    db.commit()
    print("Contraseña actualizada.")