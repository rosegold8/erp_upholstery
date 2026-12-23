"""Errores de negocio. Sus mensajes se muestran tal cual al usuario (en español)."""


class AppError(Exception):
    """Error controlado con mensaje apto para el usuario."""


class ValidationError(AppError):
    """Datos de formulario no válidos."""


class AuthError(AppError):
    """Credenciales incorrectas, cuenta bloqueada o inactiva."""


class PermissionDenied(AppError):
    """El rol del usuario no permite la operación."""

    def __init__(self, message: str = "No tiene permisos para realizar esta operación."):
        super().__init__(message)


class NotFoundError(AppError):
    """El registro solicitado no existe."""


class ConflictError(AppError):
    """Operación incompatible con el estado actual (duplicados, estados, etc.)."""


class ReservedStockError(ConflictError):
    """La salida gastaría material reservado para otros pedidos. La persona puede confirmarla."""
