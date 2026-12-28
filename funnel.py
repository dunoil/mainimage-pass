"""Aggregate funnel counters, durable when DATABASE_URL is set.

Only counts by UTC date and event name. No IP, email, filename,
image content. Verified payments dedupe on a SHA-256 hash of the
checkout id, the id itself is never stored.
Storage: Postgres (Render free) via DATABASE_URL. Without it,
in-memory plus stdout FUNNEL lines (local dev only, resets).
Test events go to a separate table, never in real totals.
"""
import datetime, hashlib, os, threading

EVENTS = ("page_view","free_check","preview_shown","checkout_start",
          "payment_verified","pro_payment_verified","download",
          "free_fix_used","quota_exhausted","paid_unlock")
_lock = threading.Lock(); _counters = {}; _test = {}; _seen_hashes = set()

def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()

def _db():
    url = os.environ.get("DATABASE_URL","").strip()
    if not url: return None
    import psycopg2
    if url.startswith("postgres://"): url = "postgresql://" + url[11:]
    conn = psycopg2.connect(url, connect_timeout=5)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS funnel_counters"
                    "(day text, event text, n bigint, PRIMARY KEY(day,event))")
        cur.execute("CREATE TABLE IF NOT EXISTS funnel_test_counters"
                    "(day text, event text, n bigint, PRIMARY KEY(day,event))")
        cur.execute("CREATE TABLE IF NOT EXISTS verified_payment_hashes"
                    "(hash text PRIMARY KEY, day text, kind text)")
    return conn

def record(event, test=False):
    if event not in EVENTS: return None
    day = _today(); count = None
    try:
        conn = _db()
    except Exception as e:
        print("FUNNEL_DB_ERROR %s" % type(e).__name__, flush=True); conn = None
    if conn is not None:
        table = "funnel_test_counters" if test else "funnel_counters"
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO %s(day,event,n) VALUES(%%s,%%s,1) "
                            "ON CONFLICT(day,event) DO UPDATE SET n=%s.n+1 "
                            "RETURNING n" % (table, table), (day, event))
                count = cur.fetchone()[0]
        finally: conn.close()
    else:
        with _lock:
            store = _test if test else _counters
            d = store.setdefault(day, {}); d[event] = d.get(event,0)+1
            count = d[event]
    print("FUNNEL %s %s %d%s" % (day, event, count, " TEST" if test else ""), flush=True)
    return count

def record_verified_payment(checkout_id, kind):
    """Count a verified payment once per checkout. Pro counted apart."""
    if not checkout_id: return False
    h = hashlib.sha256(str(checkout_id).encode()).hexdigest()
    inserted = True
    try: conn = _db()
    except Exception: conn = None
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO verified_payment_hashes(hash,day,kind) "
                            "VALUES(%s,%s,%s) ON CONFLICT(hash) DO NOTHING",
                            (h, _today(), kind))
                inserted = cur.rowcount > 0
        finally: conn.close()
    if conn is None:
        with _lock:
            inserted = h not in _seen_hashes
            _seen_hashes.add(h)
    if inserted:
        record("payment_verified")
        if kind == "pro": record("pro_payment_verified")
    return inserted

def _read_table(table):
    conn = _db()
    if conn is None: return None
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT day,event,n FROM %s ORDER BY day" % table)
            out = {}
            for day,event,n in cur.fetchall():
                out.setdefault(day,{})[event] = int(n)
            return out
    finally: conn.close()

def snapshot():
    try: data = _read_table("funnel_counters")
    except Exception: data = None
    if data is not None: return data
    with _lock: return {d:dict(_counters[d]) for d in sorted(_counters)}

def test_snapshot():
    try: data = _read_table("funnel_test_counters")
    except Exception: data = None
    if data is not None: return data
    with _lock: return {d:dict(_test[d]) for d in sorted(_test)}

def durable():
    try:
        conn = _db()
        if conn is None: return False
        conn.close(); return True
    except Exception: return False

def reset():
    with _lock: _counters.clear(); _test.clear()
