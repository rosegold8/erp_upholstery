"""Dobles en memoria para probar servicios sin base de datos."""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from tapiceria.core.models import User
from tapiceria.domain.accounting import (BalanceRow, OpenItem, Payment, StatementLine)
from tapiceria.domain.furniture import Job
from tapiceria.domain.party import Party
from tapiceria.domain.product import Category, Product
from tapiceria.domain.purchases import GoodsReceipt
from tapiceria.domain.sales import DocLine, SalesDocument, format_number
from tapiceria.domain.stock import StockMovement
from tapiceria.domain.work import WorkOrder


class FakeUsersRepo:
    def __init__(self):
        self.rows: dict[int, User] = {}
        self._next = 1

    def _copy(self, u):
        return copy.copy(u) if u else None

    def get_by_username(self, username, for_update=False):
        return self._copy(next((u for u in self.rows.values() if u.username == username), None))

    def get_by_id(self, user_id, for_update=False):
        return self._copy(self.rows.get(user_id))

    def list_all(self):
        return [self._copy(u) for u in sorted(self.rows.values(), key=lambda u: u.username)]

    def count_active_admins(self):
        return sum(1 for u in self.rows.values() if u.role == "administrador" and u.active)

    def count(self):
        return len(self.rows)

    def create(self, username, full_name, password_hash, role, must_change_password):
        uid = self._next
        self._next += 1
        self.rows[uid] = User(uid, username, full_name, role, True, must_change_password,
                              password_hash)
        return uid

    def update_profile(self, user_id, full_name, role):
        self.rows[user_id].full_name, self.rows[user_id].role = full_name, role

    def set_active(self, user_id, active):
        self.rows[user_id].active = active

    def set_password(self, user_id, password_hash, must_change):
        u = self.rows[user_id]
        u.password_hash, u.must_change_password = password_hash, must_change
        u.failed_attempts, u.locked_until = 0, None

    def register_failed_attempt(self, user_id, attempts, locked_until):
        self.rows[user_id].failed_attempts = attempts
        self.rows[user_id].locked_until = locked_until

    def register_login(self, user_id, when: datetime):
        u = self.rows[user_id]
        u.failed_attempts, u.locked_until, u.last_login = 0, None, when


class FakePartiesRepo:
    def __init__(self, prefix):
        self.prefix, self.rows, self._next = prefix, {}, 1

    def get(self, party_id, for_update=False):
        return copy.copy(self.rows.get(party_id))

    def find_by_tax_id(self, tax_id):
        return next((copy.copy(p) for p in self.rows.values() if p.tax_id == tax_id), None)

    def find_by_code(self, code):
        return next((copy.copy(p) for p in self.rows.values() if p.code == code), None)

    def search(self, text="", include_inactive=False):
        t = text.strip().lower()
        out = [p for p in self.rows.values()
               if (include_inactive or p.active)
               and (not t or any(t in (getattr(p, f) or "").lower()
                                 for f in ("name", "code", "tax_id", "email", "phone", "city")))]
        return [copy.copy(p) for p in sorted(out, key=lambda p: p.name)]

    def next_code(self):
        return f"{self.prefix}-{self._next:04d}"

    def create(self, party):
        party = copy.copy(party)
        party.id = self._next
        self._next += 1
        self.rows[party.id] = party
        return party.id

    def update(self, party):
        self.rows[party.id] = copy.copy(party)

    def set_active(self, party_id, active):
        self.rows[party_id].active = active


class FakeProductsRepo:
    def __init__(self, categories):
        self.rows, self._next, self._cats = {}, 1, categories

    def _out(self, p):
        p = copy.copy(p)
        cat = self._cats.rows.get(p.category_id)
        p.category_name = cat.name if cat else None
        return p

    def get(self, product_id, for_update=False):
        p = self.rows.get(product_id)
        return self._out(p) if p else None

    def find_by_reference(self, reference):
        return next((self._out(p) for p in self.rows.values() if p.reference == reference), None)

    def search(self, text="", category_id=None, include_inactive=False, low_stock_only=False,
               limit=1000):
        t = text.strip().lower()
        out = [p for p in self.rows.values()
               if (include_inactive or p.active)
               and (category_id is None or p.category_id == category_id)
               and (not low_stock_only or p.is_low_stock)
               and (not t or t in p.reference.lower() or t in p.name.lower())]
        return [self._out(p) for p in sorted(out, key=lambda p: p.name)][:limit]

    def create(self, p):
        p = copy.copy(p)
        p.id, p.stock = self._next, p.stock * 0
        self._next += 1
        self.rows[p.id] = p
        return p.id

    def update(self, p):
        stock, held = self.rows[p.id].stock, self.rows[p.id].reserved  # no se modifican desde el catálogo
        self.rows[p.id] = copy.copy(p)
        self.rows[p.id].stock, self.rows[p.id].reserved = stock, held

    def set_active(self, product_id, active):
        self.rows[product_id].active = active

    def set_cost(self, product_id, cost):
        self.rows[product_id].cost_price = cost


class FakeCategoriesRepo:
    def __init__(self):
        self.rows, self._next = {}, 1

    def get(self, category_id):
        return copy.copy(self.rows.get(category_id))

    def find_by_name(self, name):
        return next((copy.copy(c) for c in self.rows.values() if c.name == name), None)

    def list(self, include_inactive=False):
        return [copy.copy(c) for c in sorted(self.rows.values(), key=lambda c: c.name)
                if include_inactive or c.active]

    def create(self, name):
        c = Category(name, self._next)
        self._next += 1
        self.rows[c.id] = c
        return c.id

    def rename(self, category_id, name):
        self.rows[category_id].name = name

    def set_active(self, category_id, active):
        self.rows[category_id].active = active


class FakeRolls:
    def __init__(self, products, sales):
        self._products, self._sales, self.rows, self.held = products, sales, {}, {}

    def get(self, lot_id):
        return self.rows.get(lot_id)

    def of_product(self, product_id):
        return [x for x in self.rows.values() if x.product_id == product_id and x.quantity > 0]

    def search(self, text="", kind=None, include_empty=False):
        return [x for x in self.rows.values() if (include_empty or x.quantity > 0) and (not kind or x.kind == kind)]

    def insert(self, lot):
        self.rows[len(self.rows) + 1] = replace(lot, id=len(self.rows) + 1)
        return len(self.rows)

    def update(self, lot):
        self.rows[lot.id] = lot

    def _key(self, r):
        return r.sales_document_id, r.product_id, r.on_invoice

    def _changed(self):
        for p in self._products.rows.values():
            p.reserved = sum((r.quantity for r in self.held.values() if r.product_id == p.id), Decimal(0))

    def reserve(self, r):
        assert self._key(r) not in self.held
        self.held[self._key(r)] = r
        self._changed()

    def set_reserved(self, r, quantity):
        if quantity > 0:
            self.held[self._key(r)] = replace(r, quantity=quantity)
        else:
            del self.held[self._key(r)]
        self._changed()

    def release(self, document_id):
        self.held = {k: r for k, r in self.held.items() if k[0] != document_id}
        self._changed()

    def reservations(self, product_id=None):
        out = []
        for r in self.held.values():
            p = self._products.rows[r.product_id]
            if product_id in (None, p.id):
                out.append(replace(r, order_number=self._sales.rows[r.sales_document_id].full_number,
                                   product_name=p.name, unit=p.unit, stock=p.stock, reserved=p.reserved))
        return out


class FakeAttachments:
    def __init__(self):
        self.rows, self._next = {}, 1

    def add(self, a, user_id):
        self.rows[self._next] = replace(a, id=self._next, created_at=datetime.now())
        self._next += 1
        return self._next - 1

    def list(self, entity, entity_id):
        return [a for a in self.rows.values() if (a.entity, a.entity_id) == (entity, entity_id)]

    def get(self, attachment_id):
        return self.rows.get(attachment_id)

    def delete(self, attachment_id):
        del self.rows[attachment_id]


class FakeFurniture:
    def __init__(self, customers, sales):
        self._customers, self._sales, self.rows = customers, sales, {}

    def lock(self, item_id):
        pass

    def get(self, item_id):
        f = self.rows.get(item_id)
        return f and replace(f, customer_name=self._customers.rows[f.customer_id].name)

    def search(self, text="", customer_id=None, include_inactive=False):
        return [self.get(i) for i, f in self.rows.items() if customer_id in (None, f.customer_id)
                and (include_inactive or f.active) and text.lower() in f.name.lower()]

    def jobs(self, item_id):
        return [Job(d.id, d.doc_type, d.full_number, d.issue_date or date.today(), d.status, ln.description, ln.quantity,
                    ln.line_subtotal) for d in reversed(self._sales.rows.values()) for ln in d.lines
                if ln.furniture_id == item_id]

    def insert(self, f):
        self.rows[len(self.rows) + 1] = replace(f, id=len(self.rows) + 1)
        return len(self.rows)

    def update(self, f):
        self.rows[f.id] = f


class FakeStockRepo:
    def __init__(self, products, users):
        self._products, self._users = products, users
        self.movements: list[StockMovement] = []

    def apply_delta(self, product_id, delta):
        self._products.rows[product_id].stock += delta

    def add_movement(self, product_id, movement_type, quantity, unit_cost, reason, ref_type,
                     ref_id, user_id, lot_id=None):
        p = self._products.rows[product_id]
        u = self._users.rows.get(user_id)
        m = StockMovement(len(self.movements) + 1, product_id, p.reference, p.name,
                          movement_type, quantity, unit_cost, reason, ref_type, ref_id,
                          u.full_name if u else "?", datetime.now(), lot_id)
        self.movements.append(m)
        return m.id

    def list_movements(self, product_id=None, movement_type=None, date_from=None, date_to=None,
                       limit=500):
        out = [m for m in self.movements
               if (product_id is None or m.product_id == product_id)
               and (not movement_type or m.movement_type == movement_type)
               and (date_from is None or m.created_at.date() >= date_from)
               and (date_to is None or m.created_at.date() <= date_to)]
        return list(reversed(out))[:limit]


class FakeSettings:
    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class FakeCompany:
    def __init__(self):
        self._logo = None

    def logo(self):
        return self._logo

    def set_logo(self, data):
        self._logo = data


class FakeBilling:
    def __init__(self, sales):
        self._sales, self.fixed, self.rows = sales, {}, []

    def add_party(self, document_id, party, data):
        assert (document_id, party) not in self.fixed
        self.fixed[(document_id, party)] = copy.copy(data)

    def parties(self, document_id):
        return {p: copy.copy(c) for (d, p), c in self.fixed.items() if d == document_id}

    def chain(self, for_update=False):
        return len(self.rows), self.rows[-1].hash if self.rows else ""

    def append(self, r):
        self.rows.append(copy.copy(r))

    def records(self):
        return [copy.copy(r) for r in self.rows]

    def mismatched_documents(self):
        return []


class FakeSeries:
    def __init__(self):
        self.last = {}

    def next_number(self, code, year):
        self.last[(code, year)] = self.last.get((code, year), 0) + 1
        return self.last[(code, year)]


class FakeSalesRepo:
    def __init__(self, customers):
        self.rows, self._next, self._customers = {}, 1, customers
        self._line = 0

    def _out(self, d):
        d = copy.deepcopy(d)
        c = self._customers.rows.get(d.customer_id)
        d.customer_name = c.name if c else None
        d.customer_tax_id = c.tax_id if c else None
        return d

    def get(self, doc_id, for_update=False):
        d = self.rows.get(doc_id)
        return self._out(d) if d else None

    def search(self, doc_type=None, status=None, customer_id=None, text="", date_from=None,
               date_to=None, limit=500):
        out = [d for d in self.rows.values()
               if (not doc_type or d.doc_type == doc_type) and (not status or d.status == status)
               and (customer_id is None or d.customer_id == customer_id)
               and (not text or text.lower() in (d.full_number or "").lower())
               and (date_to is None or (d.issue_date or date.today()) <= date_to)]
        return [self._out(d) for d in sorted(out, key=lambda d: -d.id)][:limit]

    def children(self, parent_id):
        return [self._out(d) for d in self.rows.values() if d.parent_id == parent_id]

    def vat_breakdown(self, date_from, date_to):
        acc = {}
        for d in self.rows.values():
            if (d.doc_type in ("factura", "rectificativa") and d.status in ("emitido", "anulado")
                    and d.issue_date and date_from <= d.issue_date <= date_to):
                sign = 1 if d.doc_type == "factura" else -1
                for ln in d.lines:
                    b, v = acc.get(ln.vat_rate, (Decimal("0"), Decimal("0")))
                    acc[ln.vat_rate] = (b + sign * ln.line_subtotal, v + sign * ln.line_vat)
        return [(r, b, v) for r, (b, v) in sorted(acc.items())]

    def max_issue_date(self, series, year):
        dates = [d.issue_date for d in self.rows.values()
                 if d.series == series and d.year == year and d.issue_date]
        return max(dates) if dates else None

    def insert(self, d):
        d = copy.deepcopy(d)
        d.id, self._next = self._next, self._next + 1
        self._number_lines(d)
        self.rows[d.id] = d
        return d.id

    def _number_lines(self, d):
        for ln in d.lines:
            self._line += 1
            ln.id = self._line

    def rectified_lines(self, invoice_id):
        return [copy.copy(ln) for d in self.rows.values() for ln in d.lines
                if d.parent_id == invoice_id and d.doc_type == "rectificativa"]

    def replace_draft(self, d):
        cur = self.rows[d.id]
        assert cur.status == "borrador"
        for f in ("customer_id", "subtotal", "vat_total", "total", "notes", "operation_date"):
            setattr(cur, f, getattr(d, f))
        cur.lines = copy.deepcopy(d.lines)
        self._number_lines(cur)

    def delete_draft(self, doc_id):
        if self.rows[doc_id].status == "borrador":
            del self.rows[doc_id]

    def set_status(self, doc_id, status):
        self.rows[doc_id].status = status

    def set_issued(self, doc_id, status, series, year, number, issue_date, due_date,
                   fiscal_type=None):
        d = self.rows[doc_id]
        d.status, d.series, d.year, d.number = status, series, year, number
        d.full_number = format_number(series, year, number)
        d.issue_date, d.due_date, d.fiscal_type = issue_date, due_date, fiscal_type
        return d.full_number


class FakePurchasesRepo:
    def __init__(self, suppliers, products, users):
        self.rows, self._next, self._line = {}, 1, 1
        self.receipts, self._rid = [], 1
        self._suppliers, self._products, self._users = suppliers, products, users

    def _out(self, o):
        o = copy.deepcopy(o)
        s = self._suppliers.rows.get(o.supplier_id)
        o.supplier_name = s.name if s else None
        for ln in o.lines:
            p = self._products.rows.get(ln.product_id)
            ln.product_reference, ln.product_name = (p.reference, p.name) if p else ("", "")
        return o

    def get(self, order_id, for_update=False):
        o = self.rows.get(order_id)
        return self._out(o) if o else None

    def search(self, statuses=None, supplier_id=None, text="", date_from=None, date_to=None,
               limit=500):
        out = [o for o in self.rows.values()
               if (not statuses or o.status in statuses)
               and (supplier_id is None or o.supplier_id == supplier_id)
               and (not text or text.lower() in (o.number or "").lower())]
        return [self._out(o) for o in sorted(out, key=lambda o: -o.id)][:limit]

    def _store_lines(self, o):
        for ln in o.lines:
            ln.id, self._line = self._line, self._line + 1
            ln.received_qty = ln.received_qty * 0

    def insert(self, o):
        o = copy.deepcopy(o)
        o.id, self._next = self._next, self._next + 1
        o.status = "borrador"
        self._store_lines(o)
        self.rows[o.id] = o
        return o.id

    def replace_draft(self, o):
        cur = self.rows[o.id]
        assert cur.status == "borrador"
        for f in ("supplier_id", "order_date", "expected_date", "subtotal", "vat_total",
                  "total", "notes"):
            setattr(cur, f, getattr(o, f))
        cur.lines = copy.deepcopy(o.lines)
        self._store_lines(cur)

    def delete_draft(self, order_id):
        if self.rows[order_id].status == "borrador":
            del self.rows[order_id]

    def set_status(self, order_id, status):
        self.rows[order_id].status = status

    def set_sent(self, order_id, number):
        self.rows[order_id].status, self.rows[order_id].number = "enviado", number

    def set_supplier_invoice(self, order_id, ref, due):
        self.rows[order_id].supplier_invoice_ref, self.rows[order_id].due_date = ref, due

    def add_receipt(self, order_id, user_id, notes):
        u = self._users.rows.get(user_id)
        r = GoodsReceipt(self._rid, datetime.now(), u.full_name if u else "?", notes)
        self._rid += 1
        self.receipts.append(r)
        self._order_of = {**getattr(self, "_order_of", {}), r.id: order_id}
        return r.id

    def add_receipt_line(self, receipt_id, order_line_id, quantity):
        for o in self.rows.values():
            for ln in o.lines:
                if ln.id == order_line_id:
                    ln.received_qty += quantity
                    rec = next(r for r in self.receipts if r.id == receipt_id)
                    p = self._products.rows[ln.product_id]
                    rec.lines.append((p.reference, p.name, quantity))

    def list_receipts(self, order_id):
        return [copy.deepcopy(r) for r in self.receipts if self._order_of[r.id] == order_id]

    def set_received(self, order_id, status, received_total, due_date):
        o = self.rows[order_id]
        o.status, o.received_total = status, received_total
        o.due_date = o.due_date or due_date


class FakeExpenses:
    """Sin facturas recibidas: los gastos se prueban con la base real (test_expenses_db)."""
    def invoice_for_order(self, order_id):
        return None


class FakePaymentsRepo:
    def __init__(self, sales, purchases, customers, suppliers, users):
        self.rows, self._next = {}, 1
        self._sales, self._purchases = sales, purchases
        self._customers, self._suppliers, self._users = customers, suppliers, users

    def insert(self, p):
        p = copy.deepcopy(p)
        p.id, self._next = self._next, self._next + 1
        p.created_at = datetime.now()
        self.rows[p.id] = p
        return p.id

    def get(self, payment_id, for_update=False):
        p = self.rows.get(payment_id)
        return copy.deepcopy(p) if p else None

    def void(self, payment_id, reason):
        self.rows[payment_id].voided, self.rows[payment_id].void_reason = True, reason

    def _live(self, **match):
        return [p for p in self.rows.values() if not p.voided
                and all(getattr(p, k) == v for k, v in match.items())]

    def paid_for_document(self, doc_id):
        return sum((p.amount for p in self._live(sales_document_id=doc_id, direction="cobro")),
                   Decimal("0.00"))

    def paid_for_order(self, order_id):
        return sum((p.amount for p in self._live(purchase_order_id=order_id, direction="pago")),
                   Decimal("0.00"))

    def list(self, direction=None, party_id=None, date_from=None, date_to=None,
             include_voided=False, limit=500):
        out = []
        for p in self.rows.values():
            if direction and p.direction != direction:
                continue
            if party_id is not None and party_id not in (p.customer_id, p.supplier_id):
                continue
            if p.voided and not include_voided:
                continue
            if (date_from and p.paid_on < date_from) or (date_to and p.paid_on > date_to):
                continue
            q = copy.deepcopy(p)
            party = (self._customers if p.customer_id else self._suppliers).rows.get(
                p.customer_id or p.supplier_id)
            q.party_name = party.name if party else None
            out.append(q)
        return sorted(out, key=lambda p: (p.paid_on, p.id), reverse=True)[:limit]

    def customer_balances(self):
        out = []
        for c in sorted(self._customers.rows.values(), key=lambda c: c.name):
            billed = sum((d.total if d.doc_type == "factura" else -d.total
                          for d in self._sales.rows.values()
                          if d.customer_id == c.id and d.doc_type in ("factura", "rectificativa")
                          and d.status in ("emitido", "anulado")), Decimal("0.00"))
            paid = sum((p.amount for p in self._live(customer_id=c.id, direction="cobro")),
                       Decimal("0.00"))
            out.append(BalanceRow(c.id, c.name, billed, paid))
        return out

    def supplier_balances(self):
        out = []
        for s in sorted(self._suppliers.rows.values(), key=lambda s: s.name):
            billed = sum((o.received_total for o in self._purchases.rows.values()
                          if o.supplier_id == s.id), Decimal("0.00"))
            paid = sum((p.amount for p in self._live(supplier_id=s.id, direction="pago")),
                       Decimal("0.00"))
            out.append(BalanceRow(s.id, s.name, billed, paid))
        return out

    def open_invoices(self, customer_id=None):
        out = []
        for d in sorted(self._sales.rows.values(), key=lambda d: (d.due_date or date.max, d.id)):
            if d.doc_type != "factura" or d.status != "emitido":
                continue
            if customer_id is not None and d.customer_id != customer_id:
                continue
            paid = self.paid_for_document(d.id)
            total = d.total - sum((ln.line_subtotal + ln.line_vat
                                   for ln in self._sales.rectified_lines(d.id)), Decimal("0.00"))
            if total - paid > 0:
                c = self._customers.rows[d.customer_id]
                out.append(OpenItem(d.id, d.full_number, c.id, c.name, d.issue_date, d.due_date,
                                    total, paid))
        return out

    def open_purchases(self, supplier_id=None):
        out = []
        for o in sorted(self._purchases.rows.values(), key=lambda o: o.id):
            if o.status not in ("parcial", "recibido"):
                continue
            if supplier_id is not None and o.supplier_id != supplier_id:
                continue
            paid = self.paid_for_order(o.id)
            if o.received_total - paid > 0:
                s = self._suppliers.rows[o.supplier_id]
                out.append(OpenItem(o.id, o.number, s.id, s.name, o.order_date, o.due_date,
                                    o.received_total, paid))
        return out

    def customer_statement_lines(self, customer_id):
        zero, out = Decimal("0.00"), []
        for d in self._sales.rows.values():
            if (d.customer_id == customer_id and d.doc_type in ("factura", "rectificativa")
                    and d.status in ("emitido", "anulado")):
                fact = d.doc_type == "factura"
                out.append(StatementLine(d.issue_date, ("Factura " if fact else "Rectificativa ")
                                         + d.full_number, d.total if fact else zero,
                                         zero if fact else d.total, created=datetime.now()))
        for p in self._live(customer_id=customer_id, direction="cobro"):
            out.append(StatementLine(p.paid_on, f"Cobro ({p.method})", zero, p.amount,
                                     created=p.created_at))
        return out

    def supplier_statement_lines(self, supplier_id):
        zero, out = Decimal("0.00"), []
        for o in self._purchases.rows.values():
            if o.supplier_id == supplier_id and o.received_total > 0:
                out.append(StatementLine(o.order_date, f"Pedido recibido {o.number}",
                                         o.received_total, zero))
        for p in self._live(supplier_id=supplier_id, direction="pago"):
            out.append(StatementLine(p.paid_on, f"Pago ({p.method})", zero, p.amount,
                                     created=p.created_at))
        return out


class FakeAudit:
    def __init__(self):
        self.entries: list[tuple] = []
        self.changes: list[dict | None] = []        # en paralelo a `entries`

    def log(self, user_id, action, entity=None, entity_id=None, detail=None, changes=None):
        self.entries.append((user_id, action, entity, entity_id, detail))
        self.changes.append(changes)


class FakeLedger:
    """Solo el cierre: los asientos se prueban con la base real (test_ledger_db)."""

    def __init__(self):
        self.closed = None

    def lock(self, exclusive):
        pass

    def closed_until(self):
        return self.closed


class FakeBank:
    """Sin extractos: la conciliación se prueba con la base real (test_treasury_db)."""

    def is_matched(self, payment_id):
        return False


class FakeEstimates:
    def __init__(self, sales):
        self._sales, self.rows, self.kinds, self._next = sales, {}, {}, 1

    def insert(self, e):
        self.rows[self._next] = replace(e, id=self._next)
        self._next += 1
        return self._next - 1

    def get(self, item_id):
        return self.rows.get(item_id)

    def delete_unused(self, ids):
        used = {ln.estimate_id for d in self._sales.rows.values() for ln in d.lines}
        for i in set(ids) - used:
            del self.rows[i]

    def types(self, include_inactive=False):
        return sorted((t for t in self.kinds.values() if include_inactive or t.active), key=lambda t: t.name)

    def insert_type(self, p):
        self.kinds[len(self.kinds) + 1] = replace(p, id=len(self.kinds) + 1)
        return len(self.kinds)

    def update_type(self, p):
        self.kinds[p.id] = p


class FakeWork:
    def __init__(self, sales, furniture, users, products):
        self._sales, self._furniture, self._users, self._products = sales, furniture, users, products
        self.rows, self.entries, self.used = {}, {}, {}
        self.jobs = []                       # lo que devuelve profits()

    def lock(self, order_id):
        pass

    def get(self, order_id):
        w = self.rows.get(order_id)
        if w is None:
            return None
        doc = self._sales.get(w.sales_document_id)
        ln = next(x for x in doc.lines if x.id == w.sales_line_id)
        f = self._furniture.rows.get(ln.furniture_id)
        mine = self.times(order_id)
        return replace(w, order_number=doc.full_number, customer_name=doc.customer_name, description=ln.description,
                       quantity=ln.quantity, furniture_name=f.name if f else "", estimate_id=ln.estimate_id,
                       marks=dict(w.marks), minutes=sum(t.minutes or 0 for t in mine),
                       running=any(t.minutes is None for t in mine))

    def of_document(self, document_id):
        return [self.get(i) for i, w in self.rows.items() if w.sales_document_id == document_id]

    def search(self, text="", status=None):
        out = [w for w in map(self.get, self.rows) if status in (None, w.status)
               and text.lower() in f"{w.order_number} {w.customer_name} {w.description} {w.furniture_name}".lower()]
        return sorted(out, key=lambda w: (w.promised_on is None, w.promised_on or date.min, w.id))

    def insert(self, document_id, line_id):
        self.rows[len(self.rows) + 1] = WorkOrder(document_id, line_id, id=len(self.rows) + 1)
        return len(self.rows)

    def _set(self, order_id, **kw):
        self.rows[order_id] = replace(self.rows[order_id], **kw)

    def update(self, order_id, promised_on, notes):
        self._set(order_id, promised_on=promised_on, notes=notes)

    def set_status(self, order_id, status, delivered_on=None):
        self._set(order_id, status=status, delivered_on=delivered_on)

    def close_stage(self, order_id, mark, user_id):
        assert mark.stage not in self.rows[order_id].marks
        self._set(order_id, marks={**self.rows[order_id].marks, mark.stage: mark})

    def reopen_stage(self, order_id, stage):
        self._set(order_id, marks={k: v for k, v in self.rows[order_id].marks.items() if k != stage})

    def times(self, order_id):
        return sorted((t for t in self.entries.values() if t.work_order_id == order_id), key=lambda t: (t.started_at, t.id))

    def time(self, entry_id):
        return self.entries.get(entry_id)

    def running(self, user_id):
        return next((t for t in self.entries.values() if t.user_id == user_id and t.minutes is None), None)

    def insert_time(self, t):
        i = len(self.entries) + 1
        self.entries[i] = replace(t, id=i, user_name=self._users.rows[t.user_id].full_name)
        return i

    def set_minutes(self, entry_id, minutes, correction=""):
        self.entries[entry_id] = replace(self.entries[entry_id], minutes=minutes, correction=correction)

    def materials(self, order_id):
        return [m for m in self.used.values() if m.work_order_id == order_id]

    def material(self, material_id):
        return self.used.get(material_id)

    def insert_material(self, m, user_id):
        i, p = len(self.used) + 1, self._products.rows[m.product_id]
        self.used[i] = replace(m, id=i, product_name=p.name, unit=p.unit)
        return i

    def set_returned(self, material_id):
        self.used[material_id] = replace(self.used[material_id], returned=True)

    def profits(self, date_from, date_to, include_open=False):
        return [j for j in self.jobs if (date_from <= j.delivered_on <= date_to if j.delivered_on else include_open)]

    def already_out(self, document_id):
        out = {}
        for m in self.used.values():
            if self.rows[m.work_order_id].sales_document_id == document_id and not m.returned and m.from_line:
                out[m.product_id] = out.get(m.product_id, Decimal(0)) + m.from_line
        return out


class FakeUow:
    """Un único almacén compartido entre «transacciones». Si la transacción termina con
    una excepción se restaura el estado anterior (como un rollback real)."""

    def __init__(self):
        self.users = FakeUsersRepo()
        self.audit = FakeAudit()
        self.customers = FakePartiesRepo("C")
        self.suppliers = FakePartiesRepo("P")
        self.categories = FakeCategoriesRepo()
        self.products = FakeProductsRepo(self.categories)
        self.stock = FakeStockRepo(self.products, self.users)
        self.settings = FakeSettings()
        self.company = FakeCompany()
        self.series = FakeSeries()
        self.sales = FakeSalesRepo(self.customers)
        self.estimates = FakeEstimates(self.sales)
        self.rolls = FakeRolls(self.products, self.sales)
        self.furniture = FakeFurniture(self.customers, self.sales)
        self.work = FakeWork(self.sales, self.furniture, self.users, self.products)
        self.attachments = FakeAttachments()
        self.billing = FakeBilling(self.sales)
        self.purchases = FakePurchasesRepo(self.suppliers, self.products, self.users)
        self.expenses = FakeExpenses()
        self.ledger = FakeLedger()
        self.bank = FakeBank()
        self.payments = FakePaymentsRepo(self.sales, self.purchases, self.customers,
                                         self.suppliers, self.users)

    def __call__(self):
        return self

    def __enter__(self):
        self._snapshot = copy.deepcopy(self.__dict__)
        return self

    def __exit__(self, exc_type, *rest):
        snap = self.__dict__.pop("_snapshot")
        if exc_type is not None:
            self.__dict__.update(snap)
        return False


# Ficha completa para los clientes de prueba y empresa que ya puede facturar
ADDRESS = dict(address="Calle Luna 3", postal_code="07002", city="Palma")


def fill_company(uow_factory) -> None:
    with uow_factory() as uow:
        for k, v in dict(name="Tapicería Ejemplo", tax_id="87654321X", address="Calle Mayor 1",
                         postal_code="07001", city="Palma").items():
            uow.settings.set(f"company_{k}", v)
