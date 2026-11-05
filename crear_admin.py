from getpass import getpass
from sqlalchemy import select

from database import Base, engine, SessionLocal
from models import Usuario
from seguridad import hashear_clave

Base.metadata.create_all(engine)

username = input("Nombre de usuario del administrador: ").strip().lower()
nombre = input("Nombre completo: ").strip()
clave = getpass("Contraseña (mínimo 8 caracteres): ")
clave2 = getpass("Repite la contraseña: ")

if not username or not nombre or len(clave) < 8 or clave != clave2:
    print("Datos incompletos, o las contraseñas no coinciden o son muy cortas.")
    raise SystemExit(1)

with SessionLocal() as db:
    if db.scalar(select(Usuario).where(Usuario.username == username)):
        print("Ese usuario ya existe.")
        raise SystemExit(1)
    db.add(Usuario(username=username, nombre=nombre,
                   clave_hash=hashear_clave(clave), rol="admin"))
    db.commit()

print("Administrador creado. Ya puedes iniciar el servidor.")