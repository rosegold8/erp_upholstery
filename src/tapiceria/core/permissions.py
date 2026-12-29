"""Roles y permisos. Formato de permiso: '<modulo>.<accion>'."""
from __future__ import annotations

from .errors import PermissionDenied

ADMIN = "administrador"
VENDEDOR = "vendedor"
ALMACEN = "almacen"
CONTABILIDAD = "contabilidad"

ROLES = (ADMIN, VENDEDOR, ALMACEN, CONTABILIDAD)

ROLE_LABELS = {
    ADMIN: "Administrador",
    VENDEDOR: "Vendedor",
    ALMACEN: "Almacén",
    CONTABILIDAD: "Contabilidad",
}

_PERMISSIONS: dict[str, frozenset[str]] = {
    ADMIN: frozenset({"*"}),
    VENDEDOR: frozenset({
        "inicio.ver",
        "clientes.ver", "clientes.editar",
        "productos.ver", "stock.ver",
        "ventas.ver", "ventas.editar", "presupuestos.ver_margen",
        "trabajos.ver", "trabajos.editar",
    }),
    ALMACEN: frozenset({
        "inicio.ver",
        "productos.ver", "productos.editar",
        "stock.ver", "stock.editar",
        "proveedores.ver", "proveedores.editar",
        "compras.ver", "compras.editar",
        "trabajos.ver", "trabajos.editar",
    }),
    CONTABILIDAD: frozenset({
        "inicio.ver",
        "clientes.ver", "proveedores.ver",
        "ventas.ver", "compras.ver", "presupuestos.ver_margen",
        "contabilidad.ver", "contabilidad.editar", "ventas.rectificar",
        "gastos.ver", "gastos.editar",
        "asientos.editar", "tesoreria.editar",
        "informes.ver",
    }),
}


def can(role: str, permission: str) -> bool:
    perms = _PERMISSIONS.get(role, frozenset())
    return "*" in perms or permission in perms


def require(role: str, permission: str) -> None:
    if not can(role, permission):
        raise PermissionDenied()
