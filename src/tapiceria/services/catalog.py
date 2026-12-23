"""Casos de uso del catálogo: productos y categorías."""
from __future__ import annotations

from typing import Callable

from ..core import permissions
from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.models import User
from ..domain.changes import diff
from ..domain.rolls import Lot
from ..domain.product import Category, Product, clean_category_name, clean_product


_AUDITED = ("reference", "name", "description", "category_id", "kind", "unit", "sale_price",
            "cost_price", "vat_rate", "min_stock", "usable_width_cm", "pattern_repeat_cm",
            "by_roll")


class CatalogService:
    def __init__(self, uow_factory: Callable):
        self._uow = uow_factory

    # ---------- productos ----------
    def search(self, actor: User, text: str = "", category_id: int | None = None,
               include_inactive: bool = False, low_stock_only: bool = False) -> list[Product]:
        permissions.require(actor.role, "productos.ver")
        with self._uow() as uow:
            return uow.products.search(text, category_id, include_inactive, low_stock_only)

    def get(self, actor: User, product_id: int) -> Product:
        permissions.require(actor.role, "productos.ver")
        with self._uow() as uow:
            return self._must_get(uow, product_id)

    def create(self, actor: User, data: Product) -> int:
        permissions.require(actor.role, "productos.editar")
        p = clean_product(data)
        with self._uow() as uow:
            self._check(uow, p)
            pid = uow.products.create(p)
            uow.audit.log(actor.id, "producto_alta", "products", pid, p.reference)
        return pid

    def update(self, actor: User, data: Product) -> None:
        permissions.require(actor.role, "productos.editar")
        if data.id is None:
            raise ValidationError("Falta el identificador del producto.")
        p = clean_product(data)
        with self._uow() as uow:
            current = self._must_get(uow, p.id, for_update=True)
            if current.kind == "producto" and p.kind == "servicio" and current.stock != 0:
                raise ConflictError(
                    "No puede convertir en servicio un producto con existencias en stock.")
            self._check(uow, p)
            if current.by_roll and not p.by_roll and current.stock != 0:
                raise ConflictError("Esta tela tiene metros en rollos. Para dejar de guardarla por rollos, sus "
                                    "existencias deben estar a cero.")
            if p.by_roll and not current.by_roll:
                if current.stock < 0:
                    raise ConflictError("Las existencias están en negativo. Ajústelas en Inventario antes de "
                                        "guardar esta tela por rollos.")
                if current.stock > 0:                      # lo que ya había pasa a un primer rollo
                    uow.rolls.insert(Lot(p.id, p.usable_width_cm, current.stock, current.stock))
            uow.products.update(p)
            uow.audit.log(actor.id, "producto_edicion", "products", p.id, p.reference,
                          changes=diff(current, p, _AUDITED))

    def set_active(self, actor: User, product_id: int, active: bool) -> None:
        permissions.require(actor.role, "productos.editar")
        with self._uow() as uow:
            self._must_get(uow, product_id, for_update=True)
            uow.products.set_active(product_id, active)
            uow.audit.log(actor.id, "producto_reactivar" if active else "producto_baja",
                          "products", product_id)

    # ---------- categorías ----------
    def list_categories(self, actor: User, include_inactive: bool = False) -> list[Category]:
        permissions.require(actor.role, "productos.ver")
        with self._uow() as uow:
            return uow.categories.list(include_inactive)

    def create_category(self, actor: User, name: str) -> int:
        permissions.require(actor.role, "productos.editar")
        name = clean_category_name(name)
        with self._uow() as uow:
            if uow.categories.find_by_name(name):
                raise ConflictError(f"Ya existe la categoría «{name}».")
            cid = uow.categories.create(name)
            uow.audit.log(actor.id, "categoria_alta", "categories", cid, name)
        return cid

    def rename_category(self, actor: User, category_id: int, name: str) -> None:
        permissions.require(actor.role, "productos.editar")
        name = clean_category_name(name)
        with self._uow() as uow:
            if uow.categories.get(category_id) is None:
                raise NotFoundError("La categoría no existe.")
            other = uow.categories.find_by_name(name)
            if other and other.id != category_id:
                raise ConflictError(f"Ya existe la categoría «{name}».")
            uow.categories.rename(category_id, name)
            uow.audit.log(actor.id, "categoria_edicion", "categories", category_id, name)

    def set_category_active(self, actor: User, category_id: int, active: bool) -> None:
        permissions.require(actor.role, "productos.editar")
        with self._uow() as uow:
            if uow.categories.get(category_id) is None:
                raise NotFoundError("La categoría no existe.")
            uow.categories.set_active(category_id, active)
            uow.audit.log(actor.id, "categoria_activar" if active else "categoria_baja",
                          "categories", category_id)

    # ---------- utilidades ----------
    @staticmethod
    def _must_get(uow, product_id: int, for_update: bool = False) -> Product:
        p = uow.products.get(product_id, for_update)
        if p is None:
            raise NotFoundError("El producto no existe.")
        return p

    @staticmethod
    def _check(uow, p: Product) -> None:
        other = uow.products.find_by_reference(p.reference)
        if other and other.id != p.id:
            raise ConflictError(
                f"La referencia {p.reference} ya pertenece a «{other.name}».")
        if p.category_id is not None:
            cat = uow.categories.get(p.category_id)
            if cat is None:
                raise ValidationError("La categoría seleccionada no existe.")
            if not cat.active:
                raise ValidationError("La categoría seleccionada está dada de baja.")
