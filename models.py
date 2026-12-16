from datetime import date, datetime
from sqlalchemy import ForeignKey, LargeBinary, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column
from database import Base
import tipos


class Empresa(Base):
    """Datos y marca de la empresa que usa la app (una sola fila, id = 1).

    El logo y los íconos se guardan en la base: así viajan con las copias de seguridad."""
    __tablename__ = "empresa"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120), default="")
    nombre_corto: Mapped[str] = mapped_column(String(15), default="")   # bajo el ícono del celular
    ruc: Mapped[str] = mapped_column(String(20), default="")
    direccion: Mapped[str] = mapped_column(String(200), default="")
    telefono: Mapped[str] = mapped_column(String(40), default="")
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    logo_tipo: Mapped[str] = mapped_column(String(20), default="")
    logo_fondo: Mapped[str] = mapped_column(String(15), default="claro")   # oscuro, claro o transparente
    icono_64: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    icono_180: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    icono_192: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    icono_512: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    actualizado: Mapped[datetime] = mapped_column(default=datetime.now)


class Proveedor(Base):
    __tablename__ = "proveedores"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120), unique=True)
    ruc: Mapped[str] = mapped_column(String(20), default="")
    telefono: Mapped[str] = mapped_column(String(40), default="")
    contacto: Mapped[str] = mapped_column(String(100), default="")
    notas: Mapped[str] = mapped_column(String(300), default="")
    activo: Mapped[bool] = mapped_column(default=True)


class Producto(Base):
    __tablename__ = "productos"

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(50), unique=True)
    nombre: Mapped[str] = mapped_column(String(200))
    tipo: Mapped[str] = mapped_column(String(30), default="insumo")
    unidad: Mapped[str] = mapped_column(String(20), default="unidad")
    stock_minimo: Mapped[float] = mapped_column(default=0)
    # Un producto desactivado no se muestra ni recibe movimientos, pero conserva su historial
    activo: Mapped[bool] = mapped_column(default=True)
    costo: Mapped[float] = mapped_column(default=0)   # costo por unidad (el de la última compra)
    precio: Mapped[float] = mapped_column(default=0)  # precio de venta por unidad
    proveedor_id: Mapped[int | None] = mapped_column(ForeignKey("proveedores.id"), default=None)  # habitual
    rinde: Mapped[float] = mapped_column(default=1)  # unidades que salen de una tanda de su receta
    # Lotes: cada entrada indica su lote y vencimiento, y cada salida de qué lote sale
    usa_lotes: Mapped[bool] = mapped_column(default=False)
    vida_util_dias: Mapped[int] = mapped_column(default=0)  # para proponer el vencimiento (0 = no se sabe)
    # Insumo químico fiscalizado (soda cáustica, carbonato…): sale en el reporte de fiscalizados
    fiscalizado: Mapped[bool] = mapped_column(default=False)
    # Para agrupar y filtrar («Detergentes», «Envases»…). Texto libre; vacío = sin categoría
    categoria: Mapped[str] = mapped_column(String(60), default="")


class StockActual(Base):
    """Stock ya calculado por producto y almacén (0 = sin almacén). Lo mantienen los triggers de
    database.preparar_stock: la app solo lo lee."""
    __tablename__ = "stock_actual"
    producto_id: Mapped[int] = mapped_column(primary_key=True)
    almacen_id: Mapped[int] = mapped_column(primary_key=True)
    stock: Mapped[float] = mapped_column(default=0)
    ultimo: Mapped[datetime | None] = mapped_column(default=None)


class Almacen(Base):
    """Un almacén o ubicación (materia prima, producto terminado, tienda…). Cada movimiento ocurre en uno."""
    __tablename__ = "almacenes"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(60), unique=True)
    activo: Mapped[bool] = mapped_column(default=True)
    creado: Mapped[datetime] = mapped_column(default=datetime.now)
    # El almacén «Reproceso»: guarda lo devuelto con fallas hasta usarlo en un reproceso. No se vende desde ahí
    reproceso: Mapped[bool] = mapped_column(default=False)


class Lote(Base):
    """Un lote de un producto: el del proveedor (insumos) o el de producción (productos terminados)."""
    __tablename__ = "lotes"
    __table_args__ = (UniqueConstraint("producto_id", "codigo"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"), index=True)
    codigo: Mapped[str] = mapped_column(String(50))
    vencimiento: Mapped[date | None] = mapped_column(default=None)
    creado: Mapped[datetime] = mapped_column(default=datetime.now)


class Movimiento(Base):
    __tablename__ = "movimientos"

    id: Mapped[int] = mapped_column(primary_key=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"))
    cantidad: Mapped[float]
    motivo: Mapped[str] = mapped_column(String(100))
    usuario: Mapped[str] = mapped_column(String(100))
    fecha: Mapped[datetime] = mapped_column(default=datetime.now)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), default=None)
    # Un movimiento anulado se conserva en el historial pero no cuenta para el stock
    anulado: Mapped[bool] = mapped_column(default=False)
    anulado_por: Mapped[str | None] = mapped_column(String(100), default=None)
    anulado_motivo: Mapped[str | None] = mapped_column(String(200), default=None)
    anulado_fecha: Mapped[datetime | None] = mapped_column(default=None)
    # Costo y precio del momento: si después cambian, el valor de este movimiento no cambia
    costo_unitario: Mapped[float | None] = mapped_column(default=None)
    precio_unitario: Mapped[float | None] = mapped_column(default=None)
    proveedor_id: Mapped[int | None] = mapped_column(ForeignKey("proveedores.id"), default=None)  # en compras
    # Consumo de insumos de una producción: apunta al movimiento de la producción
    origen_id: Mapped[int | None] = mapped_column(ForeignKey("movimientos.id"), default=None)
    # Si se registró en una presentación: "Cilindro (200 kg)" y cuántas (3). cantidad sigue en la unidad base
    presentacion: Mapped[str | None] = mapped_column(String(60), default=None)
    cantidad_presentacion: Mapped[float | None] = mapped_column(default=None)
    lote_id: Mapped[int | None] = mapped_column(ForeignKey("lotes.id"), default=None, index=True)
    almacen_id: Mapped[int | None] = mapped_column(ForeignKey("almacenes.id"), default=None, index=True)
    # Tipo fijo (compra, venta, produccion, consumo…) para reportes y cálculos; ver tipos.py.
    # Se completa solo a partir del motivo al guardar.
    tipo: Mapped[str] = mapped_column(String(20), default="")
    # N° de guía o factura, y a quién se vendió (o de quién volvió): para reclamos y para sustentar fiscalizados
    documento: Mapped[str] = mapped_column(String(60), default="")
    cliente: Mapped[str] = mapped_column(String(120), default="")
    # Cuándo se anotó de verdad. «fecha» puede ser un día anterior (se olvidaron de anotarlo ese día)
    registrado: Mapped[datetime | None] = mapped_column(default=datetime.now)
    # Última corrección (cantidad, guía, cliente o precio). Qué cambió queda en el registro de cambios
    corregido_por: Mapped[str | None] = mapped_column(String(100), default=None)
    corregido_fecha: Mapped[datetime | None] = mapped_column(default=None)


@event.listens_for(Movimiento, "before_insert")
def _poner_tipo(_mapper, _conexion, movimiento: Movimiento) -> None:
    """Todo movimiento nuevo sale con su tipo, sin que cada lugar del código tenga que acordarse."""
    if not movimiento.tipo:
        movimiento.tipo = tipos.tipo_de_motivo(movimiento.motivo)


class Registro(Base):
    """Registro de cambios: quién hizo qué y cuándo (productos, usuarios, ajustes, anulaciones…).
    Las entradas y salidas ya quedan en el historial de movimientos."""
    __tablename__ = "registro"

    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[datetime] = mapped_column(default=datetime.now, index=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), default=None)
    usuario: Mapped[str] = mapped_column(String(100))
    tipo: Mapped[str] = mapped_column(String(20))      # producto, usuario, proveedor, empresa, anulacion…
    descripcion: Mapped[str] = mapped_column(String(1000))


class Presentacion(Base):
    """Cómo viene o se despacha un producto: 1 Cilindro = 200 kg, 1 Caja = 12 unidades.
    El stock siempre se guarda en la unidad del producto; la presentación solo multiplica."""
    __tablename__ = "presentaciones"

    id: Mapped[int] = mapped_column(primary_key=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(40))
    factor: Mapped[float]   # cuántas unidades del producto trae una presentación


class RecetaInsumo(Base):
    """Un insumo de la receta de un producto: cantidad que usa una tanda."""
    __tablename__ = "receta_insumos"

    id: Mapped[int] = mapped_column(primary_key=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"), index=True)
    insumo_id: Mapped[int] = mapped_column(ForeignKey("productos.id"))
    cantidad: Mapped[float]


class ReprocesoInsumo(Base):
    """Materia prima que ya venía dentro de lo reprocesado en una producción.

    Ya se descontó cuando se fabricó el lote original: no es una salida nueva. Se calcula y se guarda
    al registrar la producción, con lo que de verdad consumió el lote de donde vienen las unidades."""
    __tablename__ = "reproceso_insumos"

    id: Mapped[int] = mapped_column(primary_key=True)
    produccion_id: Mapped[int] = mapped_column(ForeignKey("movimientos.id"), index=True)
    insumo_id: Mapped[int] = mapped_column(ForeignKey("productos.id"), index=True)
    cantidad: Mapped[float]
    # True si no se encontró la producción del lote original y se calculó con la receta actual
    estimado: Mapped[bool] = mapped_column(default=False)


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    nombre: Mapped[str] = mapped_column(String(100))
    clave_hash: Mapped[str] = mapped_column(String(200))
    rol: Mapped[str] = mapped_column(String(20), default="operario")
    activo: Mapped[bool] = mapped_column(default=True)


class IntentoFallido(Base):
    """Intentos de inicio de sesión fallidos; se guardan para que el bloqueo sobreviva a reinicios."""
    __tablename__ = "intentos_fallidos"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), index=True)
    # Equipo desde donde se intentó: los fallos de otro equipo no bloquean al dueño de la cuenta
    origen: Mapped[str | None] = mapped_column(String(64), default=None)
    fecha: Mapped[datetime] = mapped_column(default=datetime.now)


class Sesion(Base):
    __tablename__ = "sesiones"

    token: Mapped[str] = mapped_column(String(100), primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"))
    creada: Mapped[datetime] = mapped_column(default=datetime.now)
    # Último uso: la sesión se cierra tras INACTIVIDAD sin usar la app (main.py)
    ultima_actividad: Mapped[datetime | None] = mapped_column(default=datetime.now)


class OrdenCompra(Base):
    """Orden de compra a un proveedor (sale del pedido sugerido). No mueve stock: la mercadería entra
    cuando llega, con la compra registrada desde la orden."""
    __tablename__ = "ordenes_compra"

    id: Mapped[int] = mapped_column(primary_key=True)
    numero: Mapped[int] = mapped_column(unique=True)            # OC-0001, OC-0002…
    proveedor_id: Mapped[int | None] = mapped_column(ForeignKey("proveedores.id"), default=None)
    fecha: Mapped[datetime] = mapped_column(default=datetime.now)
    creada_por: Mapped[str] = mapped_column(String(100))
    nota: Mapped[str] = mapped_column(String(300), default="")
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")   # pendiente, recibida, anulada
    cerrada_por: Mapped[str | None] = mapped_column(String(100), default=None)
    cerrada_fecha: Mapped[datetime | None] = mapped_column(default=None)
    detalle_cierre: Mapped[str] = mapped_column(String(200), default="")    # documento al recibir o motivo al anular


class OrdenLinea(Base):
    __tablename__ = "ordenes_lineas"

    id: Mapped[int] = mapped_column(primary_key=True)
    orden_id: Mapped[int] = mapped_column(ForeignKey("ordenes_compra.id"), index=True)
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"))
    cantidad: Mapped[float]                                       # en la unidad del producto
    costo_unitario: Mapped[float] = mapped_column(default=0)      # estimado, por unidad


class Mezcla(Base):
    """Mezcla separada: una tanda que no se terminó (se secó o se espesó antes de echar todo) y se guarda
    para agregarla por porciones a otras producciones. Sus insumos se descuentan el día en que se mezclan:
    son los consumos del movimiento `origen_id` (cantidad 0, tipo «mezcla»). Lo que lleva por dentro sale
    de esos consumos; cada porción usada después lleva su parte, sin volver a descontarla."""
    __tablename__ = "mezclas"

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(20), unique=True)          # MZ-0001, MZ-0002…
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.id"), index=True)   # lo que se estaba haciendo
    peso: Mapped[float]                                                     # kg que se separaron
    origen_id: Mapped[int] = mapped_column(ForeignKey("movimientos.id"), index=True)
    fecha: Mapped[datetime] = mapped_column(default=datetime.now)
    usuario: Mapped[str] = mapped_column(String(100))
    nota: Mapped[str] = mapped_column(String(200), default="")


class MezclaUso(Base):
    """Una porción de una mezcla separada: agregada a una producción, o dada de baja (produccion_id vacío)."""
    __tablename__ = "mezclas_usos"

    id: Mapped[int] = mapped_column(primary_key=True)
    mezcla_id: Mapped[int] = mapped_column(ForeignKey("mezclas.id"), index=True)
    peso: Mapped[float]                                                     # kg
    produccion_id: Mapped[int | None] = mapped_column(ForeignKey("movimientos.id"), default=None, index=True)
    motivo: Mapped[str] = mapped_column(String(200), default="")           # por qué se dio de baja
    fecha: Mapped[datetime] = mapped_column(default=datetime.now)
    usuario: Mapped[str] = mapped_column(String(100))

