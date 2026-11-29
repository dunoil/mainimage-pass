# MOCKUP.md — Suppression Rescue Audit

## Idea

MainImage Pass product #2 from the shortlist: a seller pastes a listing title + bullets and uploads a main image, and gets a per-rule verdict with the exact fix for each failure, ordered by revenue impact. One-time audit, $12 per listing ($29 for a 5-pack). The moment: a suppressed listing's broken rule, named exactly, with its fix.

## Question

Does pasting a suppressed listing and getting the exact broken rule with its fix feel like a rescue?

## Verdict: holds

Clicking one fix removes the badge, the score rises 4/9 to 5/9, and the next blocker surfaces, so the rescue is felt, not just read.

## Run command

```
open index.html
```

## Three things to check

1. Load the page: the SALE badge blocker is named first, with its evidence (7,954 saturated-red pixels in the top corner) and its fix, before any click.
2. Click "Remove badge + re-check": the badge disappears from the image, the score rises 4/9 to 5/9, and the next blocker (frame fill 53%) takes its place.
3. Edit the title to under 75 characters: the title-length card flips to Pass live, and the score rises again.

## What is fake

- The shoe image is drawn on canvas for this mockup, not a real seller photo. Uploads run the same pixel checks on real pixels.
- The overlay scan is a corner heuristic (saturated-red pixels in the top corners), not OCR: it finds a red badge, it cannot read badge text or spot a white logo.
- Frame fill is the product's longest side vs the frame, an approximation of Amazon's 85% rule.
- The $12 checkout button is dead on purpose (it says so when clicked). No login, no saving, no Amazon data, no API calls, no AIsa credit spent.
- The "US 9" size fill is an example value.
- The 90–100% organic-session loss quote is real (NovaData, Jul 2026, from the shortlist) and cited on the page.
- Known nits left in place (one fix pass used): 10 buttons measure 41px tall against the 44px touch guideline, and the rules stamp in the header is 11px text. The moment run is 0 broken, 0 weak.

## What to replace before building properly

- Shoe art: drawn in `index.html` `drawExample()`; replace with real seller photos and a real image pipeline (background check, fill measurement, OCR and logo detection). No borrowed art or logos are used anywhere; fonts are system stacks only (ui-monospace, system-ui).
- Rules engine: currently client-side heuristics in the page; move to a version-stamped rules service that shows the rule date, and add the ASIN prefill (v2) via the AIsa listings endpoint ($0.10 per call).
- Add the remaining rules from the shortlist (restricted claims, policy removals) with a clear refusal for Account Health issues, which do not belong in this audit.
- Wire the $12 checkout (Creem) and the fix checklist export; keep the hero moment and the live re-check exactly as they are here.

## Build it properly

Paste after the 100x skill name: Build the Suppression Rescue Audit for real: a seller pastes title + bullets and uploads a main image (or gives an ASIN for v2 prefill via the AIsa listings endpoint, $0.10); a version-stamped rules engine checks Amazon's 2026 rules (image: pure white, ≥85% frame fill, no text/badges/logos/props/watermarks, ≥1000px longest side; title ≤75 chars, no banned characters, no word repeated more than twice; bullets and required attributes present) with OCR-based overlay detection replacing the mockup's corner heuristic; each failing rule shows its evidence and exact fix, ordered by revenue impact, with one-click apply; the report is a one-page audit at $12 per listing ($29 for 5); keep the mockup's hero moment (blocker #1 named first with its fix) and the live re-check.
