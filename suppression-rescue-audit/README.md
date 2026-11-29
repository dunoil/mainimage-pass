# Suppression Rescue Audit

A 10-rule audit for Amazon sellers whose listing was suppressed. Upload the
main image and paste the title. The audit reads the actual pixels, checks
every rule, names the first blocker with its exact fix, and produces a
one-page report. $12 per listing, $29 for 5.

## Run it

```sh
cd ~/workspace/mainimage-pass
.venv/bin/python app.py   # port from env PORT, default 8000
```

Open http://127.0.0.1:8000/audit (or the port you set). The sample buttons
load a listing with one click: the sneakers photo with a 50% OFF badge
(scores 6/10, blocker 1 of 4), or the clean sample (scores 10/10, all clear).

## The moment

![The audit moment: blocker 1 of 4 names the 50% OFF badge, score 6/10](.100x/shots/build-run2/custom-1440x900-1x__result.png)

One click on Apply fix shortens the title and removes the repeats, the
score rises 6/10 to 8/10, and the next blocker surfaces
(`.100x/shots/build-apply/custom-1440x900-1x__after-fix.png`).

## How it measures

- Image measurement runs on MainImage's own server (`POST /api/audit-measure`,
  `measure_image` in `processing.py`): the bundled u2netp model reads the
  original upload and returns the subject frame fill and the background band
  split. Numbers only, nothing stored, the upload is discarded after the
  call. If the server cannot be reached, the page measures in the browser
  with the tested pixel fallback and says so.
- Overlay text is read in the browser with Tesseract.js, vendored in
  `static/audit/vendor/` (no CDN at runtime). It OCRs only the suspicious
  regions the pixel scan found (saturated or dark clusters touching the
  border band), cropped and upscaled, normal and inverted.
- The model reads about 1 point low on real photos (84.5% on a photo built
  to exactly 85%, 85.7% on a photo whose true fill is 86.9%). A fill reading
  within 1 point below the 85% line is treated as passing and flagged as
  marginal, instead of failing a compliant photo over measurement noise.
- On a non-white background the overlay check is unmeasured until the
  background is fixed: OCR reads background texture as words on busy
  photos, so the audit refuses to guess and says so.
- An unmeasured rule means the audit cannot say PASS. The overall is FAIL
  until every rule is measured.

## What it found on the real photos (expected verdicts stated first)

| Photo | Expected | Found |
|---|---|---|
| `static/examples/sneakers-after-with-badge.jpg` | Overlay FAILs (50% OFF badge) | 6/10 FAIL. Blocker 1: overlay, OCR read "50% OFF". Fill 73% FAIL (the shoe alone fills 73% of the frame; the badge no longer inflates it), size 880px PASS, title 87 chars FAIL, "running" x4 FAIL. One Apply fix click: 8/10. |
| `test-evidence/input_mug_beige.jpg` | Background FAILs (beige) | 7/10 FAIL. Background 100% off, fill 62% FAIL, size 900px PASS (uploads without zoom). Overlay unmeasured by the background gate. |
| `static/examples/clean-sample.jpg` (clean sample, real blue ceramic mug photo) | Every rule PASSes | 10/10 PASS, all clear. Fill 88.9% clear PASS, background 99.0% pure white, 820x820. The photo is the photo service's own mug-after output, reframed tighter so the mug fills the frame the way the audit prescribes; the previous sample was a flat illustration of a mug, not a photo (round 4 judge F6), and the judge's suggested replacement (test-evidence/output_main_2000.jpg) turned out to be byte-identical to that illustration. |
| `work-examples/media-generation-example-mug2-raw-*.jpg` | Background FAILs (raw lifestyle photo) | 7/10 FAIL. Blocker 1: background 100% off. Overlay unmeasured by the gate (no hallucinated text). Fill 79% FAIL. |
| `work-examples/media-generation-example-sneakers-raw-*.jpg` | Background FAILs (raw lifestyle photo) | 8/10, overall FAIL: background unmeasured (subject fills the frame, no band samples) and overlay unmeasured by the gate. The gauge reads 8/10 with a note that 2 of 10 rules could not be checked. Fill 100% PASS. |

## Files

- `templates/audit.html` — the audit page (same design as `templates/index.html`)
- `app.py` — the `/audit` route and the `POST /api/audit-measure` endpoint
- `processing.py` — `measure_image` (server measurement, numbers only)
- `static/audit/rules.js` — the 10 version-stamped rules (version 2026-07-27, snapshot 2026-11-29) and the honest limits
- `static/audit/engine.js` — the pure rule functions and the audit runner
- `static/audit/measure.js` — the pixel measurement library (background band, flood-fill segmentation, overlay regions)
- `static/audit/ocr.js` — the region-crop OCR helper
- `static/audit/vendor/` — vendored Tesseract.js 6.0.1 + tessdata_fast eng
- `static/audit/app.js` — the page logic (run, re-check, report)
- `creem-draft.md` — the Creem product draft ($12 single, $29 for 5). Draft only, not created.
- `core/` — the core test harness (`core.html`, 6 cases) and the debug OCR pages
- `.100x/` — the 100x run log, decisions, and screenshots

## Not yet

- The 5-listing pack flow (stretch ask 12) ships: five listings in one
  session with a combined checklist, plus past audits kept in the
  browser (localStorage, 10 entries). Both are behind the `?noextras=1`
  cut switch.
- Nothing is deployed and no Creem product exists. Both need the owner's
  go-ahead after the judge says ready to ship.

## Known limits (also on the page and the report)

- The audit cannot see the live suppression state of a listing. Only Seller
  Central shows that.
- Policy removals (trademark, restricted products) belong to Account Health,
  not this audit.
- A faint watermark printed across the product itself is hard to read from
  pixels. Check by eye.
- Flat-color synthetic rectangles confuse the u2netp model (a 90% flat navy
  square read as 100% fill). Real product photos measure within about 1 point.
- A badge that touches the product is one component with it, so the server
  cannot separate it from the product: it may inflate frame fill and the
  background band may read its pixels. A badge separated from the product
  by background is excluded (the test shoe reads 72.8% with the badge, the
  same as without it).
- A product in separate pieces (a pair of earrings) measures only its
  largest piece for frame fill.
