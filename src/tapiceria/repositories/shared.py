"""Fragmentos de SQL que usan varios repositorios: cada criterio se define una sola vez."""

PAYMENT_SELECT = (
    "SELECT p.*, COALESCE(c.name, s.name) AS party_name,"
    " COALESCE(d.full_number, si.number, o.number) AS document_number, u.full_name AS user_name"
    " FROM payments p LEFT JOIN customers c ON c.id=p.customer_id"
    " LEFT JOIN suppliers s ON s.id=p.supplier_id"
    " LEFT JOIN sales_documents d ON d.id=p.sales_document_id"
    " LEFT JOIN purchase_orders o ON o.id=p.purchase_order_id"
    " LEFT JOIN supplier_invoices si ON si.id=p.supplier_invoice_id"
    " LEFT JOIN users u ON u.id=p.user_id")

# Facturas y rectificativas que cuentan en libros, IVA y saldos (una anulada la compensa su rectificativa)
ISSUED_INVOICES = "d.doc_type IN ('factura','rectificativa') AND d.status IN ('emitido','anulado')"

# Pedidos sin factura registrada: de ellos se debe lo recibido
NOT_INVOICED = ("NOT EXISTS (SELECT 1 FROM supplier_invoice_orders x JOIN supplier_invoices i"
                " ON i.id=x.invoice_id AND i.voided=0 WHERE x.order_id=o.id)")
