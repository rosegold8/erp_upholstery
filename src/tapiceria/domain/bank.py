"""Extractos del banco, propuestas de conciliación y previsión de tesorería (Python puro)."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from ..core.errors import ValidationError
from .accounting import OpenItem, Payment
from .tax import ZERO

PENDING, MATCHED, POSTED, DISCARDED = "pendiente", "conciliado", "anotado", "descartado"
STATUS_LABELS = {PENDING: "Pendiente", MATCHED: "Conciliado", POSTED: "Anotado en cuenta", DISCARDED: "Descartado"}
NEAR_DAYS = 7                # diferencia de fechas con la que un cobro o pago del mismo importe se propone


@dataclass
class BankAccount:
    name: str
    last4: str = ""
    active: bool = True
    id: int | None = None


@dataclass
class BankTransaction:
    booked_on: date
    amount: Decimal                        # positivo: entra dinero; negativo: sale
    concept: str
    balance: Decimal | None = None
    status: str = PENDING
    note: str | None = None
    entry_id: int | None = None
    bank_account_id: int = 0
    fingerprint: str = ""
    id: int | None = None

    @property
    def direction(self) -> str:
        return "cobro" if self.amount > 0 else "pago"


@dataclass
class Statement:
    transactions: list[BankTransaction]
    last4: str = ""                        # del propio fichero, si lo dice


def clean_bank_account(a: BankAccount) -> BankAccount:
    name, last4 = (a.name or "").strip(), (a.last4 or "").strip()
    if not name or len(name) > 80:
        raise ValidationError("Escriba un nombre para la cuenta, por ejemplo el del banco (80 caracteres como máximo).")
    if last4 and not re.fullmatch(r"\d{4}", last4):
        raise ValidationError("Escriba solo las cuatro últimas cifras de la cuenta.")
    return BankAccount(name, last4, a.active, a.id)


# ---------------------------------------------------------------- lectura de extractos
NOT_READ = ("No se reconoce el extracto. Descargue del banco el fichero «Norma 43» (o «Cuaderno 43»), o un Excel o CSV "
            "con las columnas fecha, concepto e importe.")


def decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def parse_text(text: str) -> Statement:
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if re.match(r"11\d{18}\d{12}[12]\d{14}\d{3}", first):
        return parse_norma43(text)
    failed = None
    for delimiter in sorted(";\t,", key=text.count, reverse=True):    # los conceptos pueden traer muchas comas
        try:
            return parse_rows(list(csv.reader(io.StringIO(text), delimiter=delimiter)))
        except ValidationError as exc:
            failed = failed or exc
    raise failed


def _cents(text: str) -> Decimal:
    return Decimal(text) / 100


def parse_norma43(text: str) -> Statement:
    """Norma 43 de la AEB: líneas de 80 caracteres. Comprueba los totales que trae el propio fichero."""
    out: list[BankTransaction] = []
    account, balance, count = "", ZERO, [0, 0]
    try:
        for raw in text.splitlines():
            ln = raw.rstrip("\r\n").ljust(80)
            kind = ln[:2]
            if kind == "11":
                if account and account != ln[2:20]:
                    raise ValidationError("El fichero trae varias cuentas. Descargue el extracto de cada una por separado.")
                if ln[47:50] != "978":
                    raise ValidationError("El extracto no está en euros.")
                account, count = ln[2:20], [0, 0]
                balance = _cents(ln[33:47]) * (-1 if ln[32] == "1" else 1)
            elif kind == "22":
                expense = ln[27] == "1"
                amount = _cents(ln[28:42]) * (-1 if expense else 1)
                count[0 if expense else 1] += 1
                balance += amount
                refs = " ".join(r for r in (ln[52:64].strip(), ln[64:80].strip()) if r.strip("0 "))
                out.append(BankTransaction(datetime.strptime(ln[10:16], "%y%m%d").date(), amount, refs, balance))
            elif kind == "23" and out:
                detail = " ".join((ln[4:42] + ln[42:80]).split())
                previous = out[-1].concept
                out[-1].concept = f"{previous} {detail}".strip()
            elif kind == "33":
                final = _cents(ln[59:73]) * (-1 if ln[58] == "1" else 1)
                if final != balance or [int(ln[20:25]), int(ln[39:44])] != count:
                    raise ValidationError("El extracto está incompleto: sus movimientos no suman el saldo final. "
                                          "Descárguelo otra vez.")
    except (ValueError, InvalidOperation):
        raise ValidationError("El fichero Norma 43 está dañado. Descárguelo otra vez.") from None
    return Statement(_finish(out), account[-4:])


_HEADERS = {
    "date": ("fecha operacion", "fecha contable", "f operacion", "f contable", "fecha", "fecha valor", "f valor"),
    "concept": ("concepto", "descripcion", "movimiento", "detalle", "observaciones"),
    "amount": ("importe", "cantidad", "importe eur"),
    "out": ("cargo", "cargos", "debe", "gasto", "gastos"),
    "in": ("abono", "abonos", "haber", "ingreso", "ingresos"),
    "balance": ("saldo", "saldo eur", "disponible", "saldo disponible"),
}


def _key(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z ]", " ", text).split())


def _columns(row) -> dict[str, int] | None:
    keys = [_key(c) for c in row]
    found = {field: next((keys.index(n) for n in names if n in keys), None) for field, names in _HEADERS.items()}
    found = {k: v for k, v in found.items() if v is not None}
    return found if {"date", "concept"} <= set(found) and ("amount" in found or {"out", "in"} <= set(found)) else None


def parse_amount_text(value) -> Decimal | None:
    """Entiende «1.234,56 €», «1,234.56», «-12.5» y los números de Excel. None si está vacío."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value)).quantize(Decimal("0.01"))
    text = re.sub(r"[^\d,.+\-]", "", str(value).replace("\u2212", "-"))
    if not text:
        return None
    negative = "-" in text
    text = text.replace("-", "").replace("+", "")
    if "," in text and "." in text:
        thousands = "." if text.rfind(",") > text.rfind(".") else ","
        text = text.replace(thousands, "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    amount = Decimal(text).quantize(Decimal("0.01"))
    return -amount if negative else amount


def _parse_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()[:10].strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_rows(rows: list) -> Statement:
    """Filas de un CSV o un Excel. Busca la cabecera, porque muchos bancos ponen antes el titular y las fechas."""
    start, cols = next(((i, c) for i, c in ((i, _columns(r)) for i, r in enumerate(rows[:40])) if c), (0, None))
    if cols is None:
        raise ValidationError(NOT_READ)
    out = []
    for number, row in enumerate(rows[start + 1:], start=start + 2):
        cell = lambda field: row[cols[field]] if field in cols and cols[field] < len(row) else None
        when = _parse_date(cell("date"))
        if when is None:
            if any(str(c or "").strip() for c in row) and str(cell("date") or "").strip():
                raise ValidationError(f"Fila {number}: no se entiende la fecha «{cell('date')}».")
            continue                       # fila vacía o de totales
        try:
            if "amount" in cols:
                amount = parse_amount_text(cell("amount"))
            else:
                amount = abs(parse_amount_text(cell("in")) or ZERO) - abs(parse_amount_text(cell("out")) or ZERO)
            balance = parse_amount_text(cell("balance"))
        except InvalidOperation:
            raise ValidationError(f"Fila {number}: no se entiende el importe.") from None
        if amount is None:
            raise ValidationError(f"Fila {number}: falta el importe.")
        out.append(BankTransaction(when, amount, " ".join(str(cell("concept") or "").split()), balance))
    # muchos bancos ponen primero lo más reciente: se deja siempre de más antiguo a más nuevo
    if out and out[0].booked_on > out[-1].booked_on:
        out.reverse()
    return Statement(_finish(out))


def _finish(transactions: list[BankTransaction]) -> list[BankTransaction]:
    """Descarta los de importe cero y calcula la huella. Dos movimientos idénticos del mismo extracto son distintos."""
    seen: dict[str, int] = {}
    out = []
    for t in transactions:
        if not t.amount:
            continue
        t.concept = (t.concept or "(sin concepto)")[:250]
        base = f"{t.booked_on}|{t.amount:.2f}|{t.concept.casefold()}"
        seen[base] = seen.get(base, 0) + 1
        t.fingerprint = hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()
        out.append(t)
    if not out:
        raise ValidationError("El extracto no tiene ningún movimiento.")
    return out


# ---------------------------------------------------------------- propuestas
@dataclass
class Candidate:
    """Algo que puede corresponder a un movimiento: un cobro o pago ya registrado, o un documento por cobrar o pagar."""
    kind: str                              # registrado | factura | pedido
    ref_id: int
    text: str
    party_id: int
    amount: Decimal                        # siempre positivo
    when: date | None
    suggested: bool = False


def candidates(t: BankTransaction, payments: list[Payment], items: list[OpenItem]) -> list[Candidate]:
    """Lo que coincide en importe y fecha va primero y marcado. Nada se concilia sin que lo confirme una persona."""
    target, concept = abs(t.amount), _compact(t.concept)
    ranked = []
    for p in payments:
        gap = abs((p.paid_on - t.booked_on).days)
        label = f"{p.direction.capitalize()} del {p.paid_on:%d/%m/%Y}, {p.party_name}, {p.document_number or 'a cuenta'}"
        c = Candidate("registrado", p.id, label, p.customer_id or p.supplier_id, p.amount, p.paid_on,
                      p.amount == target and gap <= NEAR_DAYS)
        ranked.append(((not c.suggested, p.amount != target, gap, 0, p.id), c))
    for i in items:
        named = len(_compact(i.number)) >= 4 and _compact(i.number) in concept
        # una factura no se puede cobrar antes de emitirla; la de un proveedor sí puede llegar después del pago
        early = (i.doc_date - t.booked_on).days if i.doc_date else 0
        if early > 0 and t.direction == "cobro":
            continue
        gap = abs(((i.due_date or i.doc_date or t.booked_on) - t.booked_on).days)
        c = Candidate(i.kind, i.doc_id, f"{i.kind.capitalize()} {i.number}, {i.party_name}, sin registrar", i.party_id,
                      i.pending, i.due_date or i.doc_date, i.pending == target and early <= NEAR_DAYS)
        ranked.append(((not c.suggested, i.pending != target and not named, not named, gap, i.doc_id), c))
    # primero lo ya registrado: elegir el documento crearía un cobro repetido
    ranked.sort(key=lambda r: (r[0][0], r[1].kind != "registrado" if r[1].suggested else False, r[0][1:]))
    return [c for _, c in ranked]


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def allocate(t: BankTransaction, chosen: list[Candidate]) -> list[Decimal]:
    """Importe que corresponde a cada elegido. Los ya registrados cuentan enteros; un documento admite una parte."""
    if not chosen:
        raise ValidationError("Elija al menos un cobro, un pago o una factura.")
    left = abs(t.amount) - sum((c.amount for c in chosen if c.kind == "registrado"), ZERO)
    out = []
    for c in chosen:
        if c.kind == "registrado":
            out.append(c.amount)
            continue
        part = min(max(left, ZERO), c.amount)
        left -= part
        out.append(part)
    if left or not all(out):
        total = sum((c.amount for c in chosen), ZERO)
        raise ValidationError(f"Lo elegido suma {total} € y el movimiento es de {abs(t.amount)} €. Elija lo que falta o "
                              "quite lo que sobra.")
    return out


# ---------------------------------------------------------------- previsión
BUCKETS = ("Vencido", "Hasta 30 días", "De 31 a 60 días", "De 61 a 90 días", "Más de 90 días")


def bucket(due: date | None, today: date) -> int:
    """Sin vencimiento se cuenta como próximo, porque se puede cobrar o pagar ya."""
    days = (due - today).days if due else 0
    return 0 if days < 0 else 1 if days <= 30 else 2 if days <= 60 else 3 if days <= 90 else 4


def forecast(collections: list[OpenItem], payments: list[OpenItem], opening: Decimal,
             today: date) -> list[tuple[str, Decimal, Decimal, Decimal]]:
    """[(tramo, cobros, pagos, saldo previsto al final del tramo)]."""
    totals = [[ZERO, ZERO] for _ in BUCKETS]
    for side, items in enumerate((collections, payments)):
        for i in items:
            totals[bucket(i.due_date, today)][side] += i.pending
    out, balance = [], opening
    for name, (cin, cout) in zip(BUCKETS, totals):
        balance += cin - cout
        out.append((name, cin, cout, balance))
    return out
