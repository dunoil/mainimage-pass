# Suppression Rescue Audit — Build Brief (MainImage Pass product #2)

Owner decision: 29 Nov 2026, full delegation ("aku percayakan semuanya ke kamu, kerjakan yang terbaik").
Pick: #2 from ~/workspace/mainimage-pass/PRODUCT-SHORTLIST.md, the researcher's
strongest recommendation. The mockup (mockups/suppression-rescue-audit/) is the idea
check; this brief is the full build. Mockup code is never reused; its verdict may
change this brief.

## Goal

A seller pastes a listing title + bullets and uploads a main image, and in under a
minute learns the exact rule that hides the listing, with the exact fix for each
failure, ordered by revenue impact.

## Moment

A suppressed listing's broken rule, named exactly, with its fix. The seller goes
from "my sales stopped and I don't know why" to "rule X, fix Y, in this order".

## Product shape (v1)

- Inputs: listing title (text), bullets (text), main image (upload).
- Output: one-page audit with a per-rule verdict (PASS / FAIL) and the exact fix
  for each failure, plus a fix checklist ordered by revenue impact. Printable and
  downloadable.
- Price: $3 per listing, $9 for a 5-listing pack. Cut from $12/$29 by Duan decision 30 Nov 2026. v1 data cost $0.00 (pure
  rules engine, no API calls).
- v2 (NOT in this build): ASIN prefill from live data via AIsa listings
  ($0.10 per prefill).

## Rules to enforce (Amazon's published 2026 rules)

Image: pure white background RGB 255,255,255; at least 85% frame fill; no text,
badges, logos, props, or watermarks; longest side at least 500px (1000px turns
on zoom, 2000px recommended); JPEG or PNG, RGB. (Corrected from 1000px
minimum by the round 1 judge, F10: Amazon accepts 500px and up, and a
compliant 880px photo must not fail the size rule.)
Title: max 75 chars (rule effective 27 July 2026); no banned characters
`! $ ? _ { } ^ ¬ ¦`; no word repeated more than twice.
Bullets: present and non-empty. Required attributes: present.
Scope refusal: policy removals (trademark, restricted products) belong to Account
Health, not this audit; the report must say so and refuse them.

## Must not break

1. Never PASS a listing that violates a checked rule (a false PASS is the product
   lying; the listing stays hidden and the seller blames us).
2. Never FAIL a compliant input (a false FAIL is crying wolf; the seller stops
   trusting the audit).
3. Every verdict names the exact rule and the exact fix.
4. Rules are version-stamped with their source date on every report (July 2026
   title rule and later changes); the product page shows the stamp.
5. The audit is honest about what it cannot check (policy removals, live
   suppression state) instead of guessing.

## Where it ships

As a page/tool added to the MainImage site, not an overhaul: the site is a Flask
app (app.py, templates/, static/, render.yaml). One new template + one route +
one nav link, same design as index.html. The build follows that shape so it
lands by adding.

## 100x run

Full 100x pipeline (Stage 0 to 8), three polish passes with a judge in every
pass, must-not-break check, judge rounds, grind until a judge says ready to
ship. Screenshots prove the moment. Number phrases from the owner: none.
`100x` CLI at ~/workspace/bin/100x.

## Hard constraints

- No paid services. No AIsa calls in v1. No scraping Amazon. No SP-API.
- Do NOT change the live site and do NOT create the Creem product. Build
  everything, judge it, then bring it to Duan for the one-tap go-ahead to
  publish (Creem product + site page). A public offering needs his explicit
  go-ahead for that specific action; general delegation does not cover it.
- No secrets in the repo. No audio on this machine.

## Evidence

- "A suppressed Amazon listing loses roughly 90 to 100 percent of its organic
  sessions inside 24 hours." (NovaData, 19 Jul 2026)
- "Nine times out of ten the cause is the main image." (PixPulse Studio, 2026)
- Full evidence and sources: ~/workspace/mainimage-pass/PRODUCT-SHORTLIST.md
  candidate #2.
