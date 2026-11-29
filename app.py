"""MainImage Pass — Flask backend.
Created 18 Nov 2026 for the Ship or Die $100K Hackathon (all code is new).

Routes:
  GET  /                  landing page + upload tool (templates/index.html)
  GET  /audit             Suppression Rescue Audit tool (templates/audit.html)
  GET  /privacy           privacy policy (templates/privacy.html)
  GET  /terms             terms of service (templates/terms.html)
  POST /api/process       multipart field "photos" (up to 10 JPG/PNG)
                          -> JSON {job_id, results:[...], download_url}
  POST /api/audit-measure multipart field "photo" (one JPG/PNG)
                          -> JSON {width, height, format, colorMode,
                             method, fill:{...}, background:{...}}
                          Numbers only; nothing is stored.
  GET  /download/<job_id> ZIP of processed images + report.html

Run:  .venv/bin/python app.py   (port from env PORT, default 8000)
"""

import gc
import io
import os
import time
import uuid
import zipfile

from flask import Flask, jsonify, request, send_file, render_template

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

# In-memory job store: job_id -> {"zip": bytes, "results": [...]}
# MVP only — no persistence, jobs vanish on restart (documented in README).
JOBS = {}


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/audit")
def audit():
    return render_template("audit.html")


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
    JOBS[job_id] = {"zip": zip_buf.getvalue(), "results": public_results}
    return jsonify({
        "job_id": job_id,
        "download_url": f"/download/{job_id}",
        "results": public_results,
    })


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
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Job not found (jobs are kept in memory only)."}), 404
    return send_file(
        io.BytesIO(job["zip"]),
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"mainimage-pass-{job_id}.zip",
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
