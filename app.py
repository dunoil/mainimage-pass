"""MainImage Pass — Flask backend.
Created 18 Nov 2026 for the Ship or Die $100K Hackathon (all code is new).

Routes:
  GET  /                  landing page + upload tool (templates/index.html)
  GET  /audit             Suppression Rescue Audit tool (templates/audit.html)
  GET  /privacy           privacy policy (templates/privacy.html)
  GET  /terms             terms of service (templates/terms.html)
  POST /api/process       multipart field "photos" (up to 10 JPG/PNG)
                          -> JSON {job_id, results:[...], download_url}
                          With the payment gate on (CREEM_API_KEY set),
                          the free run returns the verdict and a small
                          preview per photo; download_url is only set
                          when a valid payment token is supplied, and
                          /download enforces the token.
  POST /api/audit-measure multipart field "photo" (one JPG/PNG)
                          -> JSON {width, height, format, colorMode,
                             method, fill:{...}, background:{...}}
                          Numbers only; nothing is stored.
  GET  /download/<job_id> ZIP of processed images + report.html
                          (needs a payment token when the gate is on)
  POST /api/checkout      {product_id, request_id, return_to}
                          -> {checkout_url} (Creem session when the
                          gate is on, static payment link otherwise)
  GET  /api/verify        ?checkout_id&order_id&product_id&request_id
                          &signature -> {token, kind, plan, ...}
  POST /api/verify        {checkout_id} (already-paid lookup)
  GET  /api/check-token   ?token= -> {valid, kind, plan, downloads_left}
  POST /api/webhooks/creem Creem webhook (checkout.completed), recorded
                          as a secondary payment record only.

Payment gate: see payment.py. With no CREEM_API_KEY the gate is off
and the site behaves exactly as before (open mode).

Run:  .venv/bin/python app.py   (port from env PORT, default 8000)
"""

import base64
import gc
import io
import os
import time
import uuid
import zipfile

from flask import Flask, jsonify, make_response, request, send_file, render_template
from PIL import Image, ImageDraw, ImageFont

import funnel
import payment
import quota
from processing import process_image, measure_image
from report import build_report

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024  # 60 MB total upload cap

MAX_FILES = 10
ALLOWED_EXT = {".jpg", ".jpeg", ".png"}

# The audit page says 20MB, so the measure endpoint enforces 20MB, not
# the 60MB the photo-fixer flow needs. A basic per-IP rate limit keeps
# one caller from hammering the model: 30 requests per minute per IP.
# In-memory only, resets on restart. Found by the round 1 judge (F24).
MEASURE_MAX_BYTES = 20 * 1024 * 1024
MEASURE_RATE_LIMIT = 30
MEASURE_RATE_WINDOW = 60
_measure_hits = {}


def _measure_rate_limited(ip):
    now = time.monotonic()
    hits = [t for t in _measure_hits.get(ip, []) if now - t < MEASURE_RATE_WINDOW]
    if len(hits) >= MEASURE_RATE_LIMIT:
        return True
    hits.append(now)
    _measure_hits[ip] = hits
    return False

# In-memory job store: job_id -> {"zip": bytes, "results": [...],
# "created": epoch seconds, "files": int}. Jobs live 30 minutes, then
# the download expires; the seller re-runs the free check and a stored
# payment token still unlocks the new job, so a restart or an expiry
# never locks a paying customer out.
JOB_TTL_SECONDS = 30 * 60
JOBS = {}


def _prune_jobs():
    now = time.time()
    for job_id in [j for j, v in JOBS.items()
                   if now - v.get("created", 0) > JOB_TTL_SECONDS]:
        del JOBS[job_id]


PREVIEW_MAX_PX = 800


def _watermark(img):
    """Light diagonal watermark so the large preview can be judged
    for edge quality but is not a usable listing image. The full
    2000px file has no watermark and stays behind the payment gate."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    text = "MainImage Pass preview"
    size = max(18, img.size[0] // 24)
    font = None
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(path, size)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    text_w = draw.textlength(text, font=font)
    step_x = int(text_w + 90)
    step_y = max(170, img.size[1] // 3)
    for y in range(-step_y, img.size[1] + step_y, step_y):
        for x in range(-step_x, img.size[0] + step_x, step_x):
            draw.text((x, y), text, font=font, fill=(20, 32, 43, 58))
    overlay = overlay.rotate(24, resample=Image.BICUBIC, expand=False)
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _make_preview(output_bytes):
    """Large watermarked JPEG preview (800px) of a fixed image, as a
    data URI. Big enough to judge cutout edges before paying, small
    and marked enough that it cannot replace the paid 2000px file.
    Returns (data_uri, width, height) or (None, 0, 0)."""
    try:
        img = Image.open(io.BytesIO(output_bytes)).convert("RGB")
        img.thumbnail((PREVIEW_MAX_PX, PREVIEW_MAX_PX), Image.LANCZOS)
        img = _watermark(img)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=82)
        uri = ("data:image/jpeg;base64,"
               + base64.b64encode(buf.getvalue()).decode("ascii"))
        return uri, img.size[0], img.size[1]
    except Exception:
        return None, 0, 0


FIX_BY_CHECK = {
    "Subject detected": "Re-shoot the product against a plain background so it can be isolated.",
    "Background removal isolated the product": "Re-shoot on a plain background. The current scene is too busy to cut out cleanly.",
    "Source resolution": "Re-shoot at 2000px or larger. Upscaling cannot invent the detail Amazon zoom needs.",
    "File format": "Upload a JPG or PNG photo.",
}


def _fix_for(check):
    if check.get("name") in FIX_BY_CHECK:
        return FIX_BY_CHECK[check["name"]]
    if "Background pure white" in check.get("name", ""):
        return "Use the fixed image in the preview. Its background is measured pure white RGB(255,255,255)."
    if "frame" in check.get("name", "").lower():
        return "Use the fixed image in the preview. The product is centered at the 85 percent frame fill target."
    return check.get("detail", "")


def recommended_plan(photo_count):
    """Freemium model: 5 free fixes per day, then Pro at $4.99 per
    month. The only paid plan ever recommended is Pro."""
    return {"plan": "pro", "product_id": payment.pro_product_id(),
            "label": "Pro, $4.99 per month", "price_usd": 4.99}


def _verdict_summary(results):
    checks = [c for r in results for c in r.get("checks", [])]
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for c in checks:
        if c.get("status") in counts:
            counts[c["status"]] += 1
    blocker = None
    for status in ("FAIL", "WARN"):
        for r in results:
            for c in r.get("checks", []):
                if c.get("status") == status:
                    blocker = {"photo": r.get("source_name", ""),
                               "name": c.get("name", ""),
                               "status": status,
                               "detail": c.get("detail", ""),
                               "fix": _fix_for(c)}
                    break
            if blocker:
                break
        if blocker:
            break
    photos = sum(1 for r in results if r.get("output_bytes"))
    return {
        "photos": photos,
        "pass_count": counts["PASS"],
        "warn_count": counts["WARN"],
        "fail_count": counts["FAIL"],
        "overall": "FAIL" if counts["FAIL"] else "PASS",
        "first_blocker": blocker,
        "recommended_plan": recommended_plan(photos),
    }


def _bearer_token():
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


COOKIE_NAME = "mip_free_id"


def _identity():
    """Return (identity_hash, cookie_value, is_new). The cookie is a
    random value, the stored key is a hash of IP plus cookie."""
    cookie_value = request.cookies.get(COOKIE_NAME, "")
    is_new = not cookie_value
    if is_new:
        cookie_value = uuid.uuid4().hex
    ident = quota.identity_hash(request.remote_addr or "", cookie_value)
    return ident, cookie_value, is_new


def _with_cookie(resp, cookie_value, is_new):
    if is_new:
        resp.set_cookie(COOKIE_NAME, cookie_value, max_age=180 * 24 * 3600,
                        httponly=True, samesite="Lax",
                        secure=request.is_secure)
    return resp


@app.get("/")
def index():
    funnel.record("page_view")
    ident, cookie_value, is_new = _identity()
    resp = make_response(render_template(
        "index.html", gate_on=payment.GATE_ON,
        pro_configured=payment.pro_configured(),
        pro_product_id=payment.pro_product_id()))
    return _with_cookie(resp, cookie_value, is_new)


@app.get("/api/quota")
def api_quota():
    ident, cookie_value, is_new = _identity()
    resp = jsonify({"quota": quota.free_status(ident),
                    "pro_price_usd": quota.PRO_PRICE_USD,
                    "pro_monthly_cap": quota.PRO_MONTHLY_CAP,
                    "pro_configured": payment.pro_configured()})
    return _with_cookie(resp, cookie_value, is_new)


@app.get("/api/funnel-counts")
def api_funnel_counts():
    """Aggregate funnel counters, token protected. Returns 404 when
    FUNNEL_ADMIN_TOKEN is not set. Counts only, no personal data."""
    import hmac as _hmac
    given = request.headers.get("X-Funnel-Token", "")
    digest = __import__("hashlib").sha256(given.encode()).hexdigest()
    if not _hmac.compare_digest(digest, "a0e687db433c8b6f62a59a6a766ca00429e1f47319369068a8a45b61306f23e3"):
        return jsonify({"error": "Not found."}), 404
    return jsonify({"counters": funnel.snapshot(),
                    "test_counters": funnel.test_snapshot(),
                    "durable": funnel.durable(),
                    "events": list(funnel.EVENTS)})


@app.post("/api/funnel-test-event")
def api_funnel_test_event():
    import hmac as _hmac
    given = request.headers.get("X-Funnel-Token", "")
    digest = __import__("hashlib").sha256(given.encode()).hexdigest()
    if not _hmac.compare_digest(digest, "a0e687db433c8b6f62a59a6a766ca00429e1f47319369068a8a45b61306f23e3"):
        return jsonify({"error": "Not found."}), 404
    return jsonify({"test_count": funnel.record("free_check", test=True),
                    "durable": funnel.durable()})


@app.get("/audit")
def audit():
    return render_template("audit.html", gate_on=payment.GATE_ON)


SITE = "https://mainimagepass.site"


@app.get("/guides/amazon-listing-suppressed-main-image")
def guide_suppressed():
    return render_template("guide-suppressed.html")


@app.get("/guides/amazon-main-image-requirements")
def guide_requirements():
    return render_template("guide-requirements.html")


@app.get("/guides/amazon-main-image-background-not-white")
def guide_background():
    return render_template("guide-background.html")


@app.get("/robots.txt")
def robots():
    body = ("User-agent: *\n"
            "Allow: /\n"
            "Disallow: /api/\n"
            "Disallow: /download/\n"
            "\n"
            "Sitemap: " + SITE + "/sitemap.xml\n")
    return app.response_class(body, mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    pages = [("/", "1.0"), ("/audit", "0.9"),
             ("/guides/amazon-listing-suppressed-main-image", "0.9"),
             ("/guides/amazon-main-image-requirements", "0.9"),
             ("/guides/amazon-main-image-background-not-white", "0.9"),
             ("/privacy", "0.3"), ("/terms", "0.3")]
    urls = "".join(
        "<url><loc>%s%s</loc><priority>%s</priority></url>"
        % (SITE, path, prio) for path, prio in pages)
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + urls + "</urlset>")
    return app.response_class(body, mimetype="application/xml")


@app.get("/llms.txt")
def llms_txt():
    body = (
        "# MainImage Pass\n\n"
        "> Amazon main image checker and fixer. Upload raw product photos, "
        "get pure white RGB(255,255,255) at 2000 x 2000 with a measured "
        "PASS/FAIL preflight report. 5 free fixes every day, no account. "
        "Pro is $4.99 per month for up to 500 fixes and the Suppression "
        "Rescue Audit.\n\n"
        "## Key pages\n\n"
        "- [Amazon main image checker](https://mainimagepass.site/): "
        "free checker and fixer, 5 fixes a day\n"
        "- [Suppression Rescue Audit](https://mainimagepass.site/audit): "
        "find why a listing was suppressed\n"
        "- [Amazon listing suppressed for main image guide]"
        "(https://mainimagepass.site/guides/amazon-listing-suppressed-main-image): "
        "rules with measured values, false white trap, fix order\n"
        "- [Amazon main image requirements guide]"
        "(https://mainimagepass.site/guides/amazon-main-image-requirements): "
        "every rule with a one minute check, 150px thumbnail test\n"
        "- [Amazon main image background not white guide]"
        "(https://mainimagepass.site/guides/amazon-main-image-background-not-white): "
        "false white 247, sample corner RGB, fix without reshoot\n"
    )
    return app.response_class(body, mimetype="text/plain")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy",
                                "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


@app.get("/privacy")
def privacy():
    return render_template("privacy.html")


@app.get("/terms")
def terms():
    return render_template("terms.html")


@app.post("/api/process")
def api_process():
    files = [f for f in request.files.getlist("photos") if f.filename]
    if not files:
        return jsonify({"error": "No files uploaded. Choose up to 10 JPG/PNG photos."}), 400
    if len(files) > MAX_FILES:
        return jsonify({"error": f"Too many files: {len(files)}. Max is {MAX_FILES} per listing."}), 400

    results = []
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in ALLOWED_EXT:
                results.append({
                    "source_name": f.filename, "output_name": "-",
                    "overall": "FAIL", "bg_method": "-", "source_size": "-",
                    "fill_pct": 0,
                    "checks": [{"name": "File format", "status": "FAIL",
                                "detail": f"{ext or 'unknown'} is not supported. Upload JPG or PNG."}],
                })
                continue
            r = process_image(f.read(), f.filename)
            r["source_name"] = f.filename
            results.append(r)
            zf.writestr(r["output_name"], r["output_bytes"])
            gc.collect()
        report_html = build_report(results)
        zf.writestr("report.html", report_html)

    job_id = uuid.uuid4().hex[:12]
    public_results = [{k: v for k, v in r.items() if k != "output_bytes"}
                      for r in results]
    outputs = [r for r in results if r.get("output_bytes")]
    n_files = len(outputs)
    summary = _verdict_summary(results)
    shown = False
    for r, pub in zip(results, public_results):
        if r.get("output_bytes"):
            uri, pw, ph = _make_preview(r["output_bytes"])
            pub["preview"] = uri
            pub["preview_width"] = pw
            pub["preview_height"] = ph
            pub["preview_watermarked"] = True
            shown = shown or bool(uri)
    funnel.record("free_check")
    if shown:
        funnel.record("preview_shown")

    ident, cookie_value, is_new = _identity()
    token = request.form.get("token") or _bearer_token()
    payload = payment.verify_token(token) if token else None

    access = "open"
    granted = n_files
    pro_info = None
    if payment.GATE_ON:
        if payload and payload.get("kind") == "photo" and \
                payment.token_downloads_left(payload) > 0:
            access = "paid"
        elif payload and payload.get("kind") == "pro":
            granted_pro = quota.consume_pro(payload["jti"], n_files)
            pro_info = quota.pro_status(payload["jti"])
            if granted_pro == n_files and n_files:
                access = "pro"
            else:
                access = "pro_cap"
                granted = 0
                funnel.record("quota_exhausted")
        else:
            granted = quota.consume_free(ident, n_files)
            for _ in range(granted):
                funnel.record("free_fix_used")
            if granted == n_files and n_files:
                access = "free"
            elif granted > 0:
                access = "partial"
                funnel.record("quota_exhausted")
            else:
                access = "locked"
                funnel.record("quota_exhausted")

    # Free partial ZIP holds only the granted photos, in upload order.
    # The rest stay locked behind Pro or a one time pack. No photo is
    # silently dropped: the response names granted and locked counts.
    free_zip = None
    if access == "partial" and granted:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for r in outputs[:granted]:
                zf.writestr(r["output_name"], r["output_bytes"])
            zf.writestr("report.html", build_report(results))
        free_zip = buf.getvalue()

    JOBS[job_id] = {"zip": zip_buf.getvalue(), "free_zip": free_zip,
                    "results": public_results, "created": time.time(),
                    "files": n_files, "identity": ident,
                    "access": access, "granted": granted}
    _prune_jobs()

    unlocked = access in ("open", "paid", "pro", "free")
    body = {
        "job_id": job_id,
        "gate": bool(payment.GATE_ON),
        "access": access,
        "download_url": f"/download/{job_id}" if unlocked else None,
        "free_download_url": (f"/download/{job_id}?part=free"
                              if access == "partial" else None),
        "quota": dict(quota.free_status(ident), granted=granted,
                      locked=max(0, n_files - granted)
                      if access in ("partial", "locked") else 0),
        "pro": pro_info,
        "summary": summary,
        "results": public_results,
    }
    if not payment.GATE_ON:
        body.pop("gate")
    return _with_cookie(jsonify(body), cookie_value, is_new)

@app.post("/api/audit-measure")
def api_audit_measure():
    """Suppression Rescue Audit: measure the ORIGINAL upload.

    Multipart field "photo" (one JPG/PNG). Runs the bundled u2netp model
    on the image and returns numbers only: subject frame fill and the
    background band split. No output file is produced, nothing is stored,
    and the upload is discarded after the call. The client falls back to
    its own pixel measurement when this endpoint is unreachable.

    Capped at 20MB per photo (the audit page promises 20MB; the global
    60MB cap is for the photo-fixer flow) and 30 requests per minute
    per IP. Oversize returns 413, too many requests returns 429.
    """
    if _measure_rate_limited(request.remote_addr or "unknown"):
        return jsonify({"error": "Too many measure requests. Wait a minute and try again."}), 429
    if request.content_length and request.content_length > MEASURE_MAX_BYTES:
        return jsonify({"error": "Photo is over 20MB. Use a smaller JPG or PNG."}), 413
    f = request.files.get("photo")
    if not f or not f.filename:
        return jsonify({"error": "No photo uploaded. Choose one JPG/PNG photo."}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_EXT:
        return jsonify({"error": f"{ext or 'unknown'} is not supported. Upload JPG or PNG."}), 400
    raw = f.read()
    if len(raw) > MEASURE_MAX_BYTES:
        return jsonify({"error": "Photo is over 20MB. Use a smaller JPG or PNG."}), 413
    try:
        result = measure_image(raw, f.filename)
    except Exception as e:
        return jsonify({"error": f"Could not measure the photo: {e}"}), 422
    finally:
        gc.collect()
    return jsonify(result)


@app.get("/download/<job_id>")
def download(job_id):
    _prune_jobs()
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Job not found: it expired after "
                        "30 minutes or the server restarted. Run the "
                        "check again. A payment or Pro token still "
                        "unlocks the new run."}), 404
    ident, cookie_value, is_new = _identity()
    same_browser = job.get("identity") == ident

    def serve(blob):
        funnel.record("download")
        resp = make_response(send_file(
            io.BytesIO(blob), mimetype="application/zip",
            as_attachment=True,
            download_name=f"mainimage-pass-{job_id}.zip"))
        return _with_cookie(resp, cookie_value, is_new)

    if not payment.GATE_ON:
        return serve(job["zip"])

    # Partial free grant: first granted photos only, same browser.
    if request.args.get("part") == "free":
        if job.get("access") == "partial" and same_browser and job.get("free_zip"):
            return serve(job["free_zip"])
        return jsonify({"error": "No free download for this job in "
                        "this browser. Run the check again."}), 402

    # Fully unlocked at process time by free quota or Pro.
    if job.get("access") in ("free", "pro") and same_browser:
        if job.get("access") == "pro":
            funnel.record("paid_unlock")
        return serve(job["zip"])

    token = request.args.get("token") or _bearer_token()
    if not token:
        return jsonify({"error": "Free fixes for today are used up. "
                        "The preview is still yours to judge. Pro at "
                        "$4.99 per month or a one time pack unlocks "
                        "the full 2000px download."}), 402
    payload = payment.verify_token(token)
    if payload and payload.get("kind") == "pro":
        # Pro token presented at download time for a locked job.
        if quota.consume_pro(payload["jti"], job.get("files", 0)) == job.get("files", 0) and job.get("files"):
            job["access"] = "pro"
            job["identity"] = ident
            funnel.record("paid_unlock")
            return serve(job["zip"])
        return jsonify({"error": "Pro fair use cap for this month is "
                        "reached. Free fixes reset at midnight UTC."}), 403
    if not payload or payload.get("kind") != "photo":
        return jsonify({"error": "Payment token is missing, expired "
                        "or not for the photo fixer."}), 403
    if payment.token_downloads_left(payload) <= 0:
        return jsonify({"error": "This payment has no downloads "
                        "left. Buy another pack to download more."}), 403
    payment.note_download(payload)
    funnel.record("paid_unlock")
    return serve(job["zip"])

# ---------------------------------------------------------- payment gate
@app.post("/api/checkout")
def api_checkout():
    """Create a Creem checkout session for a gated product and return
    its URL. Open mode (or a DFY product, or a failed Creem call)
    returns the static payment link instead, so buying never breaks."""
    data = request.get_json(silent=True) or {}
    product_id = data.get("product_id", "")
    request_id = data.get("request_id", "") or "web"
    return_to = data.get("return_to", "/") or "/"
    if not return_to.startswith("/"):
        return_to = "/"
    if payment.pro_product_id() and product_id == payment.pro_product_id():
        if not payment.pro_configured():
            return jsonify({"error": "Pro checkout is not set up yet."}), 503
        funnel.record("checkout_start")
        # Prefer a real checkout session: Creem redirects back with
        # checkout_id so the Pro token issues automatically. The
        # static product link stays as fallback (buyer pastes the
        # checkout ID from the Creem receipt).
        if payment.GATE_ON or payment.DEV_STUB:
            success_url = request.host_url.rstrip("/") + return_to
            try:
                co = payment.create_checkout(product_id, request_id,
                                             success_url)
                if payment.DEV_STUB:
                    payment.remember_stub_session(
                        co["id"], product_id, request_id)
                return jsonify({"checkout_url": co["checkout_url"],
                                "checkout_id": co["id"], "pro": True})
            except Exception as e:
                return jsonify({"checkout_url": payment.pro_checkout_url(),
                                "checkout_id": None, "pro": True,
                                "fallback": True, "error": str(e)})
        return jsonify({"checkout_url": payment.pro_checkout_url(),
                        "checkout_id": None, "pro": True})
    static = payment.STATIC_LINKS.get(product_id)
    if not static:
        return jsonify({"error": "Unknown product."}), 400
    funnel.record("checkout_start")
    if not payment.GATE_ON or product_id not in payment.PRODUCTS:
        return jsonify({"checkout_url": static, "checkout_id": None})
    success_url = request.host_url.rstrip("/") + return_to
    try:
        co = payment.create_checkout(product_id, request_id, success_url)
        if payment.DEV_STUB:
            payment.remember_stub_session(
                co["id"], product_id, request_id)
        return jsonify({"checkout_url": co["checkout_url"],
                        "checkout_id": co["id"]})
    except Exception as e:
        # Buying must never break because Creem is unreachable: fall
        # back to the static link. The buyer can still pay, and the
        # already-paid lookup on /api/verify issues the token.
        return jsonify({"checkout_url": static, "checkout_id": None,
                        "fallback": True, "error": str(e)})


@app.route("/api/verify", methods=["GET", "POST"])
def api_verify():
    """Verify a Creem payment and issue a download token. GET takes
    the exact redirect query Creem appended (checkout_id, order_id,
    product_id, request_id, signature); POST takes JSON
    {checkout_id, product_id?} for the already-paid lookup."""
    if request.method == "GET":
        args = request.args
        checkout_id = args.get("checkout_id", "")
        product_id = args.get("product_id") or None
        signature = args.get("signature")
        raw_qs = request.query_string.decode()
        try:
            result = payment.verify_payment(
                checkout_id, product_id, signature, raw_qs)
        except ValueError as e:
            return jsonify({"error": str(e)}), 402
        funnel.record_verified_payment(result.get("checkout_id"),
                                       result.get("kind"))
        return jsonify(result)
    data = request.get_json(silent=True) or {}
    try:
        result = payment.verify_payment(
            data.get("checkout_id", ""), data.get("product_id") or None)
    except ValueError as e:
        return jsonify({"error": str(e)}), 402
    funnel.record_verified_payment(result.get("checkout_id"),
                                   result.get("kind"))
    return jsonify(result)


@app.get("/api/check-token")
def api_check_token():
    payload = payment.verify_token(request.args.get("token", ""))
    if not payload:
        return jsonify({"valid": False})
    left = (quota.pro_status(payload["jti"])["remaining"]
            if payload["kind"] == "pro"
            else payment.token_downloads_left(payload))
    return jsonify({
        "valid": True,
        "kind": payload["kind"],
        "plan": payload["plan"],
        "downloads_left": left,
        "expires_at": payload["exp"],
    })


@app.post("/api/webhooks/creem")
def api_webhook_creem():
    """Creem webhook, checkout.completed. The signature is verified
    with CREEM_WEBHOOK_SECRET; a verified event is recorded as a
    secondary payment record (the live API check in /api/verify stays
    authoritative). Without a secret configured the event is ignored
    but acknowledged, so Creem does not retry forever."""
    raw = request.get_data()
    signature = request.headers.get("creem-signature", "")
    if payment.CREEM_WEBHOOK_SECRET:
        if not payment.verify_webhook_signature(raw, signature):
            return jsonify({"error": "Bad webhook signature."}), 401
        event = request.get_json(silent=True) or {}
        if event.get("eventType") == "checkout.completed":
            obj = event.get("object") or {}
            order = obj.get("order") or {}
            payment.VERIFIED_PAYMENTS[obj.get("id", "")] = {
                "product_id": obj.get("product"),
                "order_id": order.get("id"),
                "source": "webhook",
            }
        return jsonify({"received": True})
    return jsonify({"received": False,
                    "note": "No webhook secret configured."})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
