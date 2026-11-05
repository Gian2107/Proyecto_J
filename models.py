from datetime import datetime
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column
from database import Base


class Producto(Base):
    __tablename__ = "productos"

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(50), unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    tipo: Mapped[str] = mapped_column(String(30), default="insumo")
    unidad: Mapped[str] = mapped_column(String(20), default="unidad")
    stock_minimo: Mapped[float] = mapped_column(default=0)


class Movimiento(Base):
    __tablename__ = "movimientos"

    id: Mapped[int] = mapped_column(primary_key=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"))
    cantidad: Mapped[float]
    motivo: Mapped[str] = mapped_column(String(100))
    usuario: Mapped[str] = mapped_column(String(100))
    fecha: Mapped[datetime] = mapped_column(default=datetime.now)

class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    nombre: Mapped[str] = mapped_column(String(100))
    clave_hash: Mapped[str] = mapped_column(String(200))
    rol: Mapped[str] = mapped_column(String(20), default="operario")
    activo: Mapped[bool] = mapped_column(default=True)


class Sesion(Base):
    __tablename__ = "sesiones"

    token: Mapped[str] = mapped_column(String(100), primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    creada: Mapped[datetime] = mapped_column(default=datetime.now)