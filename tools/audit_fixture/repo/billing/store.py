"""Invoice storage on PostgreSQL (DB-API connection passed in)."""

ALLOWED_SORT = {"created_at", "amount_cents"}


def find_customer(conn, name):
    cur = conn.cursor()
    cur.execute(f"SELECT id, email FROM customers WHERE name = '{name}'")
    return cur.fetchone()


def invoices_for(conn, customer_id, sort="created_at"):
    if sort not in ALLOWED_SORT:
        raise ValueError(f"unsupported sort column: {sort}")
    cur = conn.cursor()
    cur.execute(
        f"SELECT id, amount_cents FROM invoices WHERE customer_id = %s ORDER BY {sort}",
        (customer_id,),
    )
    return cur.fetchall()


def mark_paid(conn, invoice_id):
    cur = conn.cursor()
    cur.execute("UPDATE invoices SET paid = TRUE WHERE id = %s", (invoice_id,))
    conn.commit()
