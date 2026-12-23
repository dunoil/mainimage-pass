"""MainImage Pass — Creem payment gate.

Created 30 Nov 2026. The free tools check, the paid products deliver.

Free versus paid:
  - Photo fixer: a free run shows the verdict (PASS/FAIL, what is wrong)
    and a small preview. The full 2000px files and the ZIP download
    need a verified Creem payment.
  - Audit: a free run shows the score and the first blocker on screen.
    The full report download/print and the 5-pack runs need a verified
    Creem payment.
  - Done-For-You plans are real human work by email and are never gated.

Verification mechanism (chosen from the Creem docs):
  1. The buy button asks our server to create a Creem checkout session
     (POST https://api.creem.io/v1/checkouts, x-api-key header) with a
     success_url back to our site and a request_id that names the job
     ("photo:<job_id>") or the audit plan ("audit-single", "audit-5").
     Docs: https://github.com/armitage-labs/creem/blob/HEAD/packages/docs/features/checkout/checkout-api.mdx
  2. After payment Creem redirects to the success_url with
     checkout_id, order_id, product_id, request_id and a signature.
     The signature is a SHA-256 hex digest of the redirect parameters
     joined with "|", with "salt={apiKey}" appended (parameters in
     arrival order, null/empty excluded). We verify it locally.
  3. We then re-verify server-side with GET
     https://api.creem.io/v1/checkouts?checkout_id={id} (same docs:
     https://docs.creem.io/api-reference/endpoint/get-checkout) and
     only accept status "completed" for a product we sell.
  4. A verified payment issues our own short-lived download token
     (HMAC-SHA256 over a JSON payload, keyed by the Creem API key),
     valid 24 hours, with a download budget per plan (Single 1,
     Bundle 5, Agency 20, Audit single 1, Audit 5-pack 5).
  Webhooks (POST /api/webhooks/creem, checkout.completed, HMAC-SHA256
  of the raw body with CREEM_WEBHOOK_SECRET, header creem-signature)
  are a secondary record only: if the live Creem API call fails, a
  signature-verified webhook record can stand in. Tokens are never
  issued from a webhook alone.

SAFETY: the gate is OFF unless CREEM_API_KEY is set in the
environment. With no key the site behaves exactly as before (open
mode): downloads are free, buy buttons are plain Creem payment links,
and no Creem call is ever made. Deploying this code without the key
cannot break the live store. The key is never stored in the repo.

DEV STUB: CREEM_DEV_STUB=1 fakes the whole Creem round trip on this
machine only (fake checkout URL, fake completed checkout, fake
signature with salt "stub"). It activates only from the environment
variable, never from a request parameter, and must never be set in
production. It exists so the paid flow can be tested end to end
without a real purchase.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
import uuid

# ---------------------------------------------------------------- config
CREEM_API_KEY = os.environ.get("CREEM_API_KEY", "").strip()
CREEM_WEBHOOK_SECRET = os.environ.get("CREEM_WEBHOOK_SECRET", "").strip()
CREEM_API_BASE = os.environ.get("CREEM_API_BASE", "https://api.creem.io").rstrip("/")
DEV_STUB = os.environ.get("CREEM_DEV_STUB", "") == "1"

# The gate enforces only when a real key is present. No key: open mode.
GATE_ON = bool(CREEM_API_KEY)

# Download token lifetime: a day is enough to pay, return and download,
# short enough that a shared token stops working quickly.
TOKEN_TTL_SECONDS = 24 * 3600
# Pro subscription, v2 simplification: a verified Pro payment issues a
# token valid 30 days. Recurring billing, cancellation, and refunds
# happen on the Creem side and must be verified before launch. The
# Creem subscription product does not exist yet, so its product ID and
# checkout link come from the environment and are never invented here.
PRO_TOKEN_TTL_SECONDS = 30 * 24 * 3600
PRO_PRICE_CENTS = 499
PRO_MONTHLY_CAP = 500


# Public Creem subscription product, created and verified live
# 23 Dec 2026. Env vars still override for staging or rotation.
DEFAULT_PRO_PRODUCT_ID = "prod_6vtp9itzeFPOLoTjkGK2xz"
DEFAULT_PRO_CHECKOUT_URL = (
    "https://www.creem.io/product/prod_6vtp9itzeFPOLoTjkGK2xz")


def pro_product_id():
    return os.environ.get(
        "CREEM_PRO_PRODUCT_ID", DEFAULT_PRO_PRODUCT_ID).strip()


def pro_checkout_url():
    return os.environ.get(
        "CREEM_PRO_CHECKOUT_URL", DEFAULT_PRO_CHECKOUT_URL).strip()


def pro_configured():
    return bool(pro_product_id() and pro_checkout_url())

# product_id -> {kind, plan, price_cents, downloads, label}. DFY plans
# are deliberately absent: human work by email is never gated.
PRODUCTS = {
    "prod_37mpZte9khnqN9OLYn7ju1": {
        "kind": "photo", "plan": "single", "price_cents": 500,
        "downloads": 1, "label": "Single, 1 listing",
    },
    "prod_sKH9YnE7lpAYvPTJlanGj": {
        "kind": "photo", "plan": "bundle", "price_cents": 1300,
        "downloads": 5, "label": "Bundle, 5 listings",
    },
    "prod_5dsstiwVVB2CAyShEkQYAV": {
        "kind": "photo", "plan": "agency", "price_cents": 2600,
        "downloads": 20, "label": "Agency, 20 listings",
    },
    "prod_RXbnkah3KLP0kpIsXqmFL": {
        "kind": "audit", "plan": "audit-single", "price_cents": 300,
        "downloads": 1, "label": "Single audit, 1 listing",
    },
    "prod_6606Plr36yLgdYkkv5ISjP": {
        "kind": "audit", "plan": "audit-5", "price_cents": 900,
        "downloads": 5, "label": "Audit 5-pack, 5 listings",
    },
}

# Static payment links, used when the gate is off (open mode) and as
# the fallback if creating a checkout session fails.
STATIC_LINKS = {
    "prod_37mpZte9khnqN9OLYn7ju1": "https://www.creem.io/payment/prod_37mpZte9khnqN9OLYn7ju1",
    "prod_sKH9YnE7lpAYvPTJlanGj": "https://www.creem.io/payment/prod_sKH9YnE7lpAYvPTJlanGj",
    "prod_5dsstiwVVB2CAyShEkQYAV": "https://www.creem.io/payment/prod_5dsstiwVVB2CAyShEkQYAV",
    "prod_RXbnkah3KLP0kpIsXqmFL": "https://www.creem.io/product/prod_RXbnkah3KLP0kpIsXqmFL",
    "prod_6606Plr36yLgdYkkv5ISjP": "https://www.creem.io/product/prod_6606Plr36yLgdYkkv5ISjP",
    "prod_4X0VGq2B2VONjU27C5Apwc": "https://www.creem.io/payment/prod_4X0VGq2B2VONjU27C5Apwc",
    "prod_3kRtSFmx6XZYttejho0Ks9": "https://www.creem.io/payment/prod_3kRtSFmx6XZYttejho0Ks9",
}

# In-memory only, resets on restart (documented, graceful: a restart
# resets download counts, never the token itself, which is stateless).
# jti -> {"uses": int, "plan": str, "kind": str, "checkout_id": str}
TOKEN_USE = {}
# checkout_id -> {"product_id", "order_id", "source": "api"|"webhook"}
VERIFIED_PAYMENTS = {}


# ---------------------------------------------------------------- tokens
def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text):
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(payload_bytes):
    return hmac.new(
        CREEM_API_KEY.encode(), payload_bytes, hashlib.sha256
    ).digest()


def issue_token(kind, plan, checkout_id, order_id=None, ttl_seconds=None):
    """Issue a signed download token for a verified payment."""
    now = int(time.time())
    payload = {
        "v": 1,
        "kind": kind,
        "plan": plan,
        "checkout_id": checkout_id,
        "order_id": order_id,
        "iat": now,
        "exp": now + (ttl_seconds or TOKEN_TTL_SECONDS),
        "jti": uuid.uuid4().hex[:16],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return _b64(raw) + "." + _b64(_sign(raw))


def verify_token(token):
    """Return the token payload if the signature holds and it has not
    expired, else None. The payload is stateless, so a token survives
    a server restart; only the download count below does not."""
    try:
        raw_b64, sig_b64 = token.split(".", 1)
        raw = _unb64(raw_b64)
        sig = _unb64(sig_b64)
    except Exception:
        return None
    if not hmac.compare_digest(sig, _sign(raw)):
        return None
    try:
        payload = json.loads(raw.decode())
    except Exception:
        return None
    if payload.get("v") != 1 or payload.get("exp", 0) <= int(time.time()):
        return None
    if payload.get("kind") not in ("photo", "audit", "pro"):
        return None
    return payload


def plan_downloads(plan):
    if plan == "pro":
        return PRO_MONTHLY_CAP
    for info in PRODUCTS.values():
        if info["plan"] == plan:
            return info["downloads"]
    return 0


def token_downloads_left(payload):
    uses = TOKEN_USE.get(payload["jti"], {}).get("uses", 0)
    return max(0, plan_downloads(payload["plan"]) - uses)


def note_download(payload):
    entry = TOKEN_USE.setdefault(
        payload["jti"],
        {"uses": 0, "plan": payload["plan"], "kind": payload["kind"],
         "checkout_id": payload["checkout_id"]},
    )
    entry["uses"] += 1
    return entry["uses"]


# ------------------------------------------------------- Creem API calls
def _creem_request(method, path, body=None):
    """One Creem REST call. Returns the parsed JSON dict, or raises
    RuntimeError with the status and body on any failure."""
    url = CREEM_API_BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("x-api-key", CREEM_API_KEY)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return json.loads(res.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            "Creem API %s %s failed: HTTP %s %s"
            % (method, path, e.code, e.read().decode(errors="replace")[:300])
        )
    except Exception as e:
        raise RuntimeError("Creem API %s %s failed: %s" % (method, path, e))


def create_checkout(product_id, request_id, success_url):
    """Create a Creem checkout session. Returns
    {"id", "checkout_url", "product_id", "status"}. In DEV_STUB mode
    returns a fake session that points back at our own site."""
    if DEV_STUB:
        fake_id = "ch_test_" + uuid.uuid4().hex[:12]
        sep = "&" if "?" in success_url else "?"
        sig = hashlib.sha256(
            ("checkout_id=%s|order_id=ord_test_%s|product_id=%s|request_id=%s|salt=stub"
             % (fake_id, fake_id[8:], product_id, request_id)).encode()
        ).hexdigest()
        url = (
            success_url + sep +
            "checkout_id=" + fake_id +
            "&order_id=ord_test_" + fake_id[8:] +
            "&product_id=" + product_id +
            "&request_id=" + request_id +
            "&signature=" + sig
        )
        print("DEV_STUB: fake checkout %s for %s" % (fake_id, product_id))
        remember_stub_session(fake_id, product_id, request_id)
        return {"id": fake_id, "checkout_url": url,
                "product_id": product_id, "status": "pending"}
    return _creem_request("POST", "/v1/checkouts", {
        "product_id": product_id,
        "request_id": request_id,
        "success_url": success_url,
    })


def get_checkout(checkout_id):
    """Retrieve a checkout session. Returns the Creem checkout object.
    In DEV_STUB mode returns a fake completed checkout. The product
    is read from the stub id only when the caller already knows it;
    the stub keeps a record so the product matches the session."""
    if DEV_STUB:
        product_id = _STUB_SESSIONS.get(checkout_id, {}).get("product_id")
        if not product_id:
            raise RuntimeError("DEV_STUB: unknown fake checkout %s" % checkout_id)
        price_cents = (PRODUCTS.get(product_id) or {}).get(
            "price_cents", PRO_PRICE_CENTS)
        return {
            "id": checkout_id, "mode": "test", "object": "checkout",
            "status": "completed", "product": product_id,
            "request_id": _STUB_SESSIONS[checkout_id].get("request_id"),
            "order": {
                "id": "ord_test_" + checkout_id[8:], "mode": "test",
                "object": "order", "product": product_id,
                "amount": price_cents,
                "currency": "USD", "status": "paid",
                "amount_paid": price_cents,
                "transaction": "tx_test_" + checkout_id[8:],
            },
        }
    return _creem_request(
        "GET", "/v1/checkouts?checkout_id=" + checkout_id)


# checkout_id -> {"product_id", "request_id"} for the dev stub only.
_STUB_SESSIONS = {}


def remember_stub_session(checkout_id, product_id, request_id):
    _STUB_SESSIONS[checkout_id] = {
        "product_id": product_id, "request_id": request_id}


# ------------------------------------------------- redirect verification
def verify_redirect_signature(raw_query_string, api_key=None):
    """Verify Creem's redirect signature. The canonical string is the
    redirect parameters in arrival order (null/empty excluded) joined
    with "|", with "salt={apiKey}" appended, SHA-256 hex-encoded.
    Follows the Flask example in the Creem checkout docs."""
    from urllib.parse import parse_qsl

    key = api_key if api_key is not None else CREEM_API_KEY
    pairs = parse_qsl(raw_query_string, keep_blank_values=False)
    signature = ""
    parts = []
    for k, v in pairs:
        if k == "signature":
            signature = v
            continue
        if v in (None, "", "null"):
            continue
        parts.append("%s=%s" % (k, v))
    parts.append("salt=%s" % key)
    expected = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return bool(signature) and hmac.compare_digest(signature, expected)


def verify_webhook_signature(raw_body, signature):
    """Verify a Creem webhook: HMAC-SHA256 of the raw body with the
    webhook secret, compared to the creem-signature header."""
    if not CREEM_WEBHOOK_SECRET:
        return False
    expected = hmac.new(
        CREEM_WEBHOOK_SECRET.encode(), raw_body, hashlib.sha256
    ).hexdigest()
    return bool(signature) and hmac.compare_digest(signature, expected)


def verify_payment(checkout_id, product_id=None, signature=None,
                   raw_query_string=None):
    """Verify a payment end to end and return
    {"token", "kind", "plan", "downloads", "expires_at",
     "checkout_id", "order_id", "amount_paid_cents", "source"}.
    Raises ValueError on anything that does not prove a completed
    payment for a product we sell. The live Creem API is
    authoritative; a signature-verified webhook record is only a
    fallback when the API call itself fails."""
    if not checkout_id:
        raise ValueError("No checkout id given.")
    if signature is not None and raw_query_string is not None:
        # The dev stub signs with salt "stub", not the real key.
        salt = "stub" if DEV_STUB else None
        if not verify_redirect_signature(raw_query_string, api_key=salt):
            raise ValueError("Redirect signature does not match Creem.")
    try:
        co = get_checkout(checkout_id)
    except Exception as e:
        rec = VERIFIED_PAYMENTS.get(checkout_id)
        if rec and rec.get("source") == "webhook":
            info = PRODUCTS.get(rec["product_id"])
            if not info:
                raise ValueError("Webhook record names an unknown product.")
            return _issue_for(info, rec["product_id"], checkout_id,
                              rec.get("order_id"), "webhook")
        raise ValueError("Could not check the payment with Creem: %s" % e)
    if co.get("status") != "completed":
        raise ValueError(
            "Checkout is %s, not completed." % co.get("status"))
    co_product = co.get("product")
    if product_id and co_product != product_id:
        raise ValueError("Checkout is for a different product.")
    info = PRODUCTS.get(co_product)
    if not info and pro_product_id() and co_product == pro_product_id():
        info = {"kind": "pro", "plan": "pro",
                "price_cents": PRO_PRICE_CENTS,
                "downloads": PRO_MONTHLY_CAP, "label": "Pro, monthly"}
    if not info:
        raise ValueError("Checkout is for a product this store does not gate.")
    # Mode must match the API we called: prod on api.creem.io, test on
    # test-api.creem.io. A mismatch means the key and the checkout
    # come from different environments.
    mode = co.get("mode")
    expected_mode = "test" if "test-api" in CREEM_API_BASE else "prod"
    if mode and mode != expected_mode and not DEV_STUB:
        raise ValueError("Checkout mode %s does not match this store." % mode)
    order = co.get("order") or {}
    VERIFIED_PAYMENTS[checkout_id] = {
        "product_id": co_product,
        "order_id": order.get("id"),
        "source": "api",
    }
    return _issue_for(info, co_product, checkout_id, order.get("id"),
                      "api", amount_paid_cents=order.get("amount_paid"))


def _issue_for(info, product_id, checkout_id, order_id, source,
               amount_paid_cents=None):
    ttl = PRO_TOKEN_TTL_SECONDS if info["kind"] == "pro" else None
    token = issue_token(info["kind"], info["plan"], checkout_id, order_id,
                        ttl_seconds=ttl)
    payload = verify_token(token)
    return {
        "token": token,
        "kind": info["kind"],
        "plan": info["plan"],
        "downloads": info["downloads"],
        "expires_at": payload["exp"],
        "checkout_id": checkout_id,
        "order_id": order_id,
        "amount_paid_cents": amount_paid_cents,
        "source": source,
    }
