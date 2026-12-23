"""Payment gate tests: open mode and gated mode (dev stub).

Run:  .venv/bin/python tests/test_payment_gate.py
Starts the Flask app twice on port 8001 (once with no CREEM_API_KEY,
once with a dummy key plus CREEM_DEV_STUB=1) and checks the whole
flow over real HTTP. Uses the synthetic mug photo, no real payment,
no Creem dashboard access.

Open mode (no key) must behave exactly as before: the free run
returns a download URL and the ZIP downloads with no token.
Gate mode (key + stub) must: hide the download URL until a verified
payment, refuse the download without a token (402) and with a bad
token (403), accept the stub checkout round trip, issue a token, serve
the ZIP once for a Single token, then refuse a second download (403,
budget spent), and do the same token flow for the audit product.
The stub is off by default: with a key but no CREEM_DEV_STUB, the
checkout call must NOT return a fake ch_test_ URL.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PORT = 8001
BASE = "http://127.0.0.1:%d" % PORT
IMAGE = "/tmp/gate-test-mug.jpg"
SINGLE = "prod_37mpZte9khnqN9OLYn7ju1"
AUDIT_SINGLE = "prod_RXbnkah3KLP0kpIsXqmFL"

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


def req(method, path, body=None, headers=None, timeout=120):
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as res:
            raw = res.read()
            return res.status, res.headers.get_content_type(), raw
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get_content_type(), e.read()


def get_json(path, **kw):
    status, _, raw = req("GET", path, **kw)
    try:
        return status, json.loads(raw.decode())
    except Exception:
        return status, {"_raw": raw[:200].decode(errors="replace")}


def post_json(path, body, **kw):
    status, _, raw = req("POST", path, body=body, **kw)
    try:
        return status, json.loads(raw.decode())
    except Exception:
        return status, {"_raw": raw[:200].decode(errors="replace")}


def post_photo(path="/api/process", extra=None):
    boundary = "----gatetest"
    fields = dict(extra or {})
    img = open(IMAGE, "rb").read()
    parts = []
    for k, v in fields.items():
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, k, v)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"photos\"; "
                  "filename=\"mug.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n"
                  % boundary).encode() + img + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    body = b"".join(parts)
    r = urllib.request.Request(
        BASE + path, data=body, method="POST",
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    try:
        with urllib.request.urlopen(r, timeout=180) as res:
            return res.status, json.loads(res.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


class Server:
    def __init__(self, env):
        self.env = dict(os.environ)
        self.env["PORT"] = str(PORT)
        self.env.pop("CREEM_API_KEY", None)
        self.env.pop("CREEM_DEV_STUB", None)
        self.env.pop("CREEM_API_BASE", None)
        self.env.update(env)
        self.proc = None

    def __enter__(self):
        self.proc = subprocess.Popen(
            [os.path.join(ROOT, ".venv/bin/python"), "app.py"],
            cwd=ROOT, env=self.env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                status, _, _ = req("GET", "/", timeout=5)
                if status == 200:
                    return self
            except Exception:
                pass
            time.sleep(1)
        raise RuntimeError("server did not come up")

    def __exit__(self, *exc):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


def open_mode():
    print("== open mode (no CREEM_API_KEY) ==")
    with Server({}):
        status, _, home = req("GET", "/")
        check("home 200", status == 200, str(status))
        check("gate flag false on home", b"GATE_ON = false" in home, "")
        status, _, audit_html = req("GET", "/audit")
        check("gate flag false on audit", b"MIP_GATE = false" in audit_html, "")
        check("free and Pro pricing on page",
              b"5 free fixes" in home and b"$4.99" in home, "")
        for path in ("/audit", "/privacy", "/terms"):
            status, _, _ = req("GET", path)
            check("%s 200" % path, status == 200, str(status))
        status, data = post_photo()
        check("free process 200", status == 200, str(status) + " " + str(data)[:200])
        check("open mode returns download_url",
              bool(data.get("download_url")), str(data)[:200])
        check("no gate field in open mode", "gate" not in data, "")
        job = data.get("job_id", "")
        status, ctype, raw = req("GET", data["download_url"])
        check("open mode ZIP downloads free",
              status == 200 and ctype == "application/zip"
              and raw[:2] == b"PK", "%s %s" % (status, ctype))
        status, data = get_json("/api/check-token?token=bogus")
        check("check-token says invalid", data.get("valid") is False, str(data))


def gate_mode():
    print("== gate mode (key + CREEM_DEV_STUB=1) ==")
    with Server({"CREEM_API_KEY": "testkey123", "CREEM_DEV_STUB": "1"}):
        status, _, home = req("GET", "/")
        check("home 200", status == 200, str(status))
        check("gate flag true on home", b"GATE_ON = true" in home, "")
        status, _, audit_html = req("GET", "/audit")
        check("gate flag true on audit", b"MIP_GATE = true" in audit_html, "")
        status, data = post_photo()
        check("free process 200", status == 200, str(status) + " " + str(data)[:200])
        check("gate free quota unlocks first fix",
              data.get("gate") is True and bool(data.get("download_url"))
              and data.get("access") == "free",
              str(data)[:200])
        check("free run has previews",
              bool(data["results"]) and
              str(data["results"][0].get("preview", "")).startswith(
                  "data:image/jpeg;base64,"), "")
        job = data["job_id"]
        status, data = get_json("/download/" + job)
        check("download without token is 402", status == 402, str(status))
        status, data = get_json("/download/" + job + "?token=bogus")
        check("download with bad token is 403", status == 403, str(status))
        status, data = post_json("/api/checkout", {
            "product_id": SINGLE, "request_id": "photo:" + job,
            "return_to": "/"})
        check("checkout returns stub URL",
              status == 200 and "ch_test_" in data.get("checkout_url", ""),
              "%s %s" % (status, data))
        qs = urllib.parse.urlparse(data["checkout_url"]).query
        status, data = get_json("/api/verify?" + qs)
        check("verify stub redirect issues token",
              status == 200 and data.get("kind") == "photo"
              and data.get("plan") == "single"
              and data.get("token"), "%s %s" % (status, data))
        token = data["token"]
        status, ctype, raw = req(
            "GET", "/download/" + job + "?token=" + token)
        check("paid download serves ZIP",
              status == 200 and ctype == "application/zip"
              and raw[:2] == b"PK", "%s %s" % (status, ctype))
        status, data = get_json(
            "/download/" + job + "?token=" + token)
        check("second download refused, budget spent",
              status == 403, str(status))
        status, data = get_json(
            "/api/check-token?token=" + token)
        check("check-token shows 0 left",
              data.get("valid") is True
              and data.get("downloads_left") == 0, str(data))
        status, data = post_json("/api/verify", {"checkout_id": "ch_nope"})
        check("verify unknown checkout is 402", status == 402, str(status))
        # Audit product: same token flow, audit kind and plan.
        status, data = post_json("/api/checkout", {
            "product_id": AUDIT_SINGLE, "request_id": "audit-single",
            "return_to": "/audit"})
        check("audit checkout returns stub URL",
              status == 200 and "ch_test_" in data.get("checkout_url", ""),
              "%s %s" % (status, data))
        qs = urllib.parse.urlparse(data["checkout_url"]).query
        status, data = get_json("/api/verify?" + qs)
        check("audit verify issues audit token",
              status == 200 and data.get("kind") == "audit"
              and data.get("plan") == "audit-single", "%s %s" % (status, data))
        status, data = get_json(
            "/api/check-token?token=" + data["token"])
        check("audit token valid for audit",
              data.get("valid") is True and data.get("kind") == "audit",
              str(data))
        # Webhook without a secret is acknowledged, not recorded.
        status, data = post_json("/api/webhooks/creem", {
            "eventType": "checkout.completed", "object": {}})
        check("webhook without secret acked",
              status == 200 and data.get("received") is False, str(data))


def stub_off():
    print("== stub off (key, no CREEM_DEV_STUB) ==")
    with Server({"CREEM_API_KEY": "testkey123"}):
        status, data = post_json("/api/checkout", {
            "product_id": SINGLE, "request_id": "photo:x",
            "return_to": "/"})
        check("no fake checkout without the stub",
              "ch_test_" not in str(data), str(data))
        check("falls back to the static link",
              data.get("checkout_url", "").startswith(
                  "https://www.creem.io/payment/"), str(data))


def main():
    if not os.path.exists(IMAGE):
        subprocess.check_call(
            [sys.executable, os.path.join(ROOT, "tests/make_test_image.py"),
             IMAGE, "900"])
    open_mode()
    gate_mode()
    stub_off()
    print("== %d passed, %d failed ==" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
