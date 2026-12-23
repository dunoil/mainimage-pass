"""V2 funnel tests: large watermarked preview, verdict summary,
plan preselection, aggregate counters with no personal data, and the
download gate still refusing without a token.

Run: .venv/bin/python tests/test_v2_funnel.py
Uses the Flask test client in gate mode with the dev stub. No real
payment, no network.
"""
import base64
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ["CREEM_API_KEY"] = "testkey123"
os.environ["CREEM_DEV_STUB"] = "1"
os.environ["FUNNEL_ADMIN_TOKEN"] = "test-admin-token"
os.environ.pop("FUNNEL_COUNTERS_PATH", None)

import funnel  # noqa: E402
import app as appmod  # noqa: E402
from PIL import Image  # noqa: E402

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


def main():
    funnel.reset()
    client = appmod.app.test_client()

    res = client.get("/")
    check("home 200", res.status_code == 200, str(res.status_code))
    check("large preview copy on page",
          b"large preview" in res.data, "")
    check("free and Pro pricing on page, old packs gone",
          b"5 free fixes" in res.data and b"$4.99" in res.data
          and b"creem.io/payment" not in res.data
          and b"creem.io/product" not in res.data, "")

    example = os.path.join(ROOT, "static/examples/bottle-before.jpg")
    with open(example, "rb") as fh:
        raw = fh.read()
    res = client.post(
        "/api/process",
        data={"photos": (io.BytesIO(raw), "bottle-before.jpg")},
        content_type="multipart/form-data")
    check("free check 200", res.status_code == 200, str(res.status_code))
    data = res.get_json()
    check("first free fix unlocks download",
          data.get("gate") is True and bool(data.get("download_url"))
          and data.get("access") == "free",
          str(data)[:200])
    check("quota shows 4 left after 1 free fix",
          (data.get("quota") or {}).get("remaining") == 4,
          str(data.get("quota")))
    summary = data.get("summary") or {}
    check("summary counts present",
          summary.get("photos") == 1
          and summary.get("pass_count", 0) >= 1
          and "fail_count" in summary and "warn_count" in summary,
          str(summary))
    check("summary recommended plan is single $5",
          (summary.get("recommended_plan") or {}).get("plan") == "single"
          and (summary.get("recommended_plan") or {}).get("price_usd") == 5,
          str(summary))
    if summary.get("first_blocker"):
        check("first blocker has exact fix",
              bool(summary["first_blocker"].get("fix")),
              str(summary["first_blocker"]))

    result = data["results"][0]
    preview = result.get("preview") or ""
    check("preview is data uri", preview.startswith("data:image/jpeg;base64,"), "")
    img = Image.open(io.BytesIO(base64.b64decode(preview.split(",", 1)[1])))
    check("preview is large, about 800px",
          max(img.size) == 800, str(img.size))
    check("preview metadata matches image",
          result.get("preview_width") == img.size[0]
          and result.get("preview_height") == img.size[1]
          and result.get("preview_watermarked") is True,
          str({k: result.get(k) for k in
               ("preview_width", "preview_height", "preview_watermarked")}))
    check("preview is not full res", max(img.size) < 2000, str(img.size))

    # Watermark: a plain white canvas preview must gain dark pixels
    # from the watermark text. Pure white in, marked preview out.
    white = io.BytesIO()
    Image.new("RGB", (2000, 2000), (255, 255, 255)).save(
        white, format="JPEG", quality=95)
    uri, pw, ph = appmod._make_preview(white.getvalue())
    wimg = Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))
    darkest = min(wimg.convert("L").getdata())
    check("watermark marks the preview", darkest < 220,
          "darkest pixel %s" % darkest)
    check("watermark preview size 800", (pw, ph) == (800, 800),
          str((pw, ph)))

    job = data["job_id"]
    res = client.get("/download/" + job)
    check("free download without token succeeds",
          res.status_code == 200 and res.data[:2] == b"PK",
          str(res.status_code))
    other = appmod.app.test_client()
    res = other.get("/download/" + job)
    check("free download from another browser is 402",
          res.status_code == 402, str(res.status_code))

    # Plan selection logic.
    check("plan for 1 photo is single",
          appmod.recommended_plan(1)["plan"] == "single", "")
    check("plan for 10 photos is single, one listing",
          appmod.recommended_plan(10)["plan"] == "single", "")
    check("plan above 10 photos is bundle",
          appmod.recommended_plan(11)["plan"] == "bundle", "")

    # Checkout start counter via stub checkout.
    res = client.post("/api/checkout", json={
        "product_id": summary["recommended_plan"]["product_id"],
        "request_id": "photo:" + job, "return_to": "/"})
    check("checkout stub 200", res.status_code == 200, str(res.status_code))
    checkout_url = res.get_json()["checkout_url"]
    qs = checkout_url.split("?", 1)[1]
    res = client.get("/api/verify?" + qs)
    check("verify stub issues token",
          res.status_code == 200 and bool(res.get_json().get("token")),
          str(res.status_code))
    token = res.get_json()["token"]
    res = client.get("/download/%s?token=%s" % (job, token))
    check("paid download serves zip",
          res.status_code == 200 and res.data[:2] == b"PK",
          str(res.status_code))

    # Funnel counters: protected, aggregate, no personal data.
    res = client.get("/api/funnel-counts")
    check("funnel endpoint 404 without token",
          res.status_code == 404, str(res.status_code))
    res = client.get("/api/funnel-counts",
                     headers={"X-Funnel-Token": "wrong"})
    check("funnel endpoint 404 with wrong token",
          res.status_code == 404, str(res.status_code))
    res = client.get("/api/funnel-counts",
                     headers={"X-Funnel-Token": "test-admin-token"})
    check("funnel endpoint 200 with token",
          res.status_code == 200, str(res.status_code))
    counters = res.get_json()["counters"]
    totals = {}
    for events in counters.values():
        for name, count in events.items():
            totals[name] = totals.get(name, 0) + count
    for event in ("page_view", "free_check", "preview_shown", "checkout_start", "payment_verified", "download", "free_fix_used"):
        check("counter %s incremented" % event,
              totals.get(event, 0) >= 1, str(totals))
    blob = json.dumps(counters)
    check("counters contain no filename", "bottle" not in blob, blob)
    check("counters contain no email or ip markers",
          "@" not in blob and "127.0.0.1" not in blob, blob)
    check("counter keys are only known events",
          all(name in funnel.EVENTS
              for events in counters.values() for name in events),
          blob)
    check("unknown funnel event ignored",
          funnel.record("bottle-before.jpg") is None, "")

    print("== %d passed, %d failed ==" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
