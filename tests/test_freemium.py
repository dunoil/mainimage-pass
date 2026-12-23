"""Freemium and Pro tests.

Free: 5 photos per day full download, 6th locked with preview,
partial grant first photos free and rest locked, reset next UTC day.
Pro: token bypasses daily quota, expires after 30 days, monthly cap
500 enforced, free quota untouched. Paid pack token bypasses quota.
Quota store holds hashes and counts only.

Run: .venv/bin/python tests/test_freemium.py
"""
import datetime
import io
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ["CREEM_API_KEY"] = "testkey123"
os.environ["CREEM_DEV_STUB"] = "1"
os.environ["FUNNEL_ADMIN_TOKEN"] = "test-admin-token"
os.environ.pop("CREEM_PRO_PRODUCT_ID", None)
os.environ.pop("CREEM_PRO_CHECKOUT_URL", None)

import funnel  # noqa: E402
import payment  # noqa: E402
import quota  # noqa: E402
import app as appmod  # noqa: E402

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("PASS %s" % name)
    else:
        FAIL += 1
        print("FAIL %s %s" % (name, detail))


def post(client, count, token=None):
    with open(os.path.join(ROOT, "static/examples/mug-before.jpg"), "rb") as fh:
        raw = fh.read()
    data = {"photos": [(io.BytesIO(raw), "mug-%d.jpg" % i)
                       for i in range(count)]}
    if token:
        data["token"] = token
    res = client.post("/api/process", data=data,
                      content_type="multipart/form-data")
    return res.status_code, res.get_json()


def zip_names(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return zf.namelist()


def main():
    funnel.reset()
    quota.reset()
    quota.set_today_for_tests(datetime.date(2026, 12, 23))
    client = appmod.app.test_client()

    res = client.get("/")
    check("pricing shows 5 free and Pro $4.99",
          b"5 free fixes" in res.data and b"$4.99" in res.data
          and b"per month" in res.data, "")
    check("no unlimited claim", b"unlimited" not in res.data.lower(), "")
    check("pro checkout wired to real Creem product",
          b"prod_6vtp9itzeFPOLoTjkGK2xz" in res.data
          and b"Go Pro, $4.99 per month" in res.data, "")
    check("no em or en dash in page copy",
          "—".encode() not in res.data and "–".encode() not in res.data, "")

    res = client.get("/api/quota")
    check("quota starts at 5 left",
          res.get_json()["quota"]["remaining"] == 5, str(res.get_json()))

    # First 5 free in one batch, full download, no token.
    status, data = post(client, 5)
    check("5 free fixes granted", status == 200
          and data["access"] == "free" and data["quota"]["granted"] == 5
          and data["quota"]["remaining"] == 0, str(data)[:300])
    res = client.get(data["download_url"])
    names = zip_names(res.data) if res.status_code == 200 else []
    check("free full zip has 5 photos plus report",
          res.status_code == 200 and len(names) == 6, str(names))

    # 6th photo same day: locked, preview still works.
    status, data6 = post(client, 1)
    check("6th fix locked after quota",
          data6["access"] == "locked" and data6["download_url"] is None
          and data6["quota"]["locked"] == 1, str(data6)[:300])
    check("preview still works after quota exhausted",
          bool(data6["results"][0].get("preview")), "")
    res = client.get("/download/" + data6["job_id"])
    check("6th download blocked 402", res.status_code == 402,
          str(res.status_code))

    # Paid pack token bypasses quota and does not consume free quota.
    paid_token = payment.issue_token("photo", "single", "ch_test_paid")
    res = client.get("/download/%s?token=%s" % (data6["job_id"], paid_token))
    check("paid token unlocks locked job",
          res.status_code == 200 and res.data[:2] == b"PK",
          str(res.status_code))
    res = client.get("/api/quota")
    check("paid unlock left free quota at 0 used up, not negative",
          res.get_json()["quota"]["remaining"] == 0, str(res.get_json()))

    # Partial: fresh browser, use 3, then upload 5 with 2 left.
    client2 = appmod.app.test_client()
    client2.get("/")
    status, d = post(client2, 3)
    check("partial setup uses 3", d["quota"]["remaining"] == 2, str(d["quota"]))
    status, d = post(client2, 5)
    check("partial grants first 2, locks 3",
          d["access"] == "partial" and d["quota"]["granted"] == 2
          and d["quota"]["locked"] == 3 and bool(d["free_download_url"]),
          str(d)[:300])
    res = client2.get(d["free_download_url"])
    names = zip_names(res.data) if res.status_code == 200 else []
    check("partial free zip has exactly 2 photos plus report",
          len(names) == 3, str(names))
    res = client2.get("/download/" + d["job_id"])
    check("partial full zip still blocked without payment",
          res.status_code == 402, str(res.status_code))

    # Reset next day.
    quota.set_today_for_tests(datetime.date(2026, 12, 24))
    res = client.get("/api/quota")
    check("quota resets on new UTC day",
          res.get_json()["quota"]["remaining"] == 5, str(res.get_json()))
    status, d = post(client, 1)
    check("free fix works after reset", d["access"] == "free", str(d)[:200])

    # Pro token bypasses daily quota, free quota untouched.
    quota.set_today_for_tests(datetime.date(2026, 12, 24))
    client3 = appmod.app.test_client()
    client3.get("/")
    post(client3, 5)
    pro_token = payment.issue_token(
        "pro", "pro", "ch_test_pro",
        ttl_seconds=payment.PRO_TOKEN_TTL_SECONDS)
    payload = payment.verify_token(pro_token)
    check("pro token valid 30 days",
          payload and payload["kind"] == "pro"
          and payload["exp"] - payload["iat"] == 30 * 24 * 3600,
          str(payload))
    status, d = post(client3, 4, token=pro_token)
    check("pro bypasses exhausted daily quota",
          d["access"] == "pro" and bool(d["download_url"]), str(d)[:300])
    res = client3.get(d["download_url"])
    check("pro download succeeds", res.status_code == 200, str(res.status_code))
    res = client3.get("/api/quota")
    check("pro did not consume free quota beyond the 5 already used",
          res.get_json()["quota"]["used"] == 5, str(res.get_json()))
    check("pro usage counted 4",
          quota.pro_status(payload["jti"])["used"] == 4,
          str(quota.pro_status(payload["jti"])))

    # Pro monthly cap enforced.
    quota.consume_pro(payload["jti"], quota.PRO_MONTHLY_CAP - 4)
    status, d = post(client3, 1, token=pro_token)
    check("pro monthly cap blocks beyond 500",
          d["access"] == "pro_cap" and d["download_url"] is None,
          str(d)[:300])
    check("preview still works at pro cap",
          bool(d["results"][0].get("preview")), "")

    # Expired Pro token rejected.
    expired = payment.issue_token("pro", "pro", "ch_test_old",
                                  ttl_seconds=-10)
    check("expired pro token invalid",
          payment.verify_token(expired) is None, "")

    # Pro checkout honest when product not configured.
    res = client.post("/api/checkout", json={
        "product_id": "prod_not_configured", "request_id": "pro",
        "return_to": "/"})
    check("unknown product checkout refused, no fake url",
          res.status_code == 400, str(res.status_code))
    res = client.post("/api/checkout", json={
        "product_id": "prod_6vtp9itzeFPOLoTjkGK2xz",
        "request_id": "pro", "return_to": "/"})
    check("pro checkout returns real Creem link",
          res.status_code == 200 and res.get_json()["checkout_url"] ==
          "https://www.creem.io/product/prod_6vtp9itzeFPOLoTjkGK2xz",
          res.get_data(as_text=True)[:200])
    payment.remember_stub_session(
        "ch_stub_protest", "prod_6vtp9itzeFPOLoTjkGK2xz", "pro")
    verified = payment.verify_payment("ch_stub_protest")
    check("pro payment verifies at 499 cents via stub",
          verified["kind"] == "pro" and verified["plan"] == "pro"
          and verified["amount_paid_cents"] == 499
          and verified["downloads"] == 500, str(verified))

    # Stores contain hashes and counts only.
    blob = json.dumps(quota.snapshot_for_tests())
    check("quota store has no raw ip", "127.0.0.1" not in blob, blob)
    check("quota store has no filename or email",
          "mug" not in blob and "@" not in blob, blob)
    counters = funnel.snapshot()
    totals = {}
    for events in counters.values():
        for name, count in events.items():
            totals[name] = totals.get(name, 0) + count
    check("free_fix_used counter counts photos",
          totals.get("free_fix_used", 0) >= 15, str(totals))
    check("quota_exhausted counter recorded",
          totals.get("quota_exhausted", 0) >= 2, str(totals))
    check("paid_unlock counter recorded",
          totals.get("paid_unlock", 0) >= 2, str(totals))

    quota.set_today_for_tests(None)
    print("== %d passed, %d failed ==" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
