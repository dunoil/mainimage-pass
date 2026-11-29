/* Suppression Rescue Audit: property checker (Stage 5, kind properties).
 *
 * Runs the project's own pure functions (static/audit/rules.js,
 * engine.js, measure.js) and checks the six properties from
 * .100x/project.md over a small model, exhaustively, plus the pixel
 * measurement functions on synthetic images with hand-computed answers.
 *
 * The spec expectations below are hand-written from the brief (thresholds
 * in rules.js and the engine's documented contract), NOT copied from the
 * engine code: that is what makes a mismatch a finding instead of a
 * tautology. The engine is the code under test; the spec is the promise.
 *
 * Usage: node verify/check.cjs
 * Exit 0 when every property holds, 1 otherwise.
 * Red test: seed a defect in a throwaway copy (see verify/red/) and the
 * checker must fail with a FAIL line naming the defect.
 */

"use strict";

var Rules = require("../static/audit/rules.js");
var Engine = require("../static/audit/engine.js");
var Measure = require("../static/audit/measure.js");

var failures = [];
var checks = 0;

function fail(property, message) {
  failures.push("FAIL [" + property + "] " + message);
}
function check(property, ok, message) {
  checks++;
  if (!ok) fail(property, message);
}

/* ------------------------------------------------------------ spec */
/* The promise, from the brief. Thresholds match rules.js. */

var BANNED = ["!", "$", "?", "_", "{", "}", "^", "¬", "¦"];
var MAX_TITLE = 75;
var MAX_WORD_USES = 2;
var MIN_FILL = 85;
var FILL_MARGIN = 1;
var MIN_SIZE = 500;
var ZOOM_SIZE = 1000;
var MAX_BG_OFF_PCT = 2;
var BG_HARD_FLOOR = 180;
var OVERLAY_BG_OFF_LIMIT = 20;

function tokenize(title) {
  return (title || "").toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
}

/* Expected verdict status (and severity for FAIL) for each rule, from
 * the raw inputs. This is the spec; the engine must match it. */
function specVerdict(ruleId, input) {
  var title = input.title || "";
  var image = input.image || {};
  var bg = image.background || { sampleCount: 0 };
  var fill = image.fill || { measured: false };
  var ov = image.overlay || { method: "unavailable", found: false };
  var longest = Math.max(image.width || 0, image.height || 0);
  switch (ruleId) {
    case "img-overlay": {
      var bgTooDirty =
        !bg.sampleCount || (bg.offPct || 0) > OVERLAY_BG_OFF_LIMIT;
      if (bgTooDirty) return { status: "UNMEASURED", severity: "blocker" };
      if (ov.method === "skipped" || ov.method === "unavailable")
        return { status: "UNMEASURED", severity: "blocker" };
      if (ov.found) return { status: "FAIL", severity: "blocker" };
      return { status: "PASS", severity: "blocker" };
    }
    case "img-background": {
      if (!bg.sampleCount) return { status: "UNMEASURED", severity: "blocker" };
      if (
        bg.offPct > MAX_BG_OFF_PCT ||
        bg.offMinChannel < BG_HARD_FLOOR
      )
        return { status: "FAIL", severity: "blocker" };
      return { status: "PASS", severity: "blocker" };
    }
    case "img-fill": {
      if (!fill.measured) return { status: "UNMEASURED", severity: "blocker" };
      if (fill.fillPct < MIN_FILL - FILL_MARGIN)
        return { status: "FAIL", severity: "blocker" };
      return { status: "PASS", severity: "blocker" };
    }
    case "img-size": {
      if (!longest) return { status: "UNMEASURED", severity: "blocker" };
      if (longest < MIN_SIZE) return { status: "FAIL", severity: "blocker" };
      if (longest < ZOOM_SIZE)
        return { status: "FAIL", severity: "improvement" };
      return { status: "PASS", severity: "blocker" };
    }
    case "img-format": {
      var fmt = image.format || "OTHER";
      if (fmt === "UNKNOWN") return { status: "UNMEASURED", severity: "blocker" };
      if (fmt === "JPEG" || fmt === "PNG") {
        if (
          image.colorMode === "CMYK" ||
          image.colorMode === "Grayscale"
        )
          return { status: "FAIL", severity: "blocker" };
        return { status: "PASS", severity: "blocker" };
      }
      return { status: "FAIL", severity: "blocker" };
    }
    case "title-length":
      return {
        status: title.length <= MAX_TITLE ? "PASS" : "FAIL",
        severity: "blocker",
      };
    case "title-banned": {
      var banned = BANNED.some(function (c) {
        return title.indexOf(c) !== -1;
      });
      return { status: banned ? "FAIL" : "PASS", severity: "blocker" };
    }
    case "title-repeat": {
      var counts = {};
      tokenize(title).forEach(function (w) {
        counts[w] = (counts[w] || 0) + 1;
      });
      var repeated = Object.keys(counts).some(function (w) {
        return counts[w] > MAX_WORD_USES;
      });
      return { status: repeated ? "FAIL" : "PASS", severity: "blocker" };
    }
    case "bullets-present": {
      var n = (input.bullets || "")
        .split(/\n/)
        .map(function (l) {
          return l.trim();
        })
        .filter(function (l) {
          return l.length > 0;
        }).length;
      return { status: n > 0 ? "PASS" : "FAIL", severity: "blocker" };
    }
    case "attrs-present": {
      var attrs = input.attrs || {};
      var missing = ["brand", "color", "size"].filter(function (k) {
        return !(attrs[k] || "").trim();
      });
      return { status: missing.length === 0 ? "PASS" : "FAIL", severity: "blocker" };
    }
    default:
      throw new Error("unknown rule " + ruleId);
  }
}

/* ------------------------------------------------------------ model */
/* Exhaustive enumeration over bounded input dimensions. */

var TITLES = [
  "Velocity Men's Running Shoes, Lightweight Mesh, Navy", // compliant
  "A".repeat(76), // too long: 76 chars
  "Men's Running Shoes! Best Deal?", // banned ! and ?
  "Running Running Running Shoes for Running Athletes Running Daily", // running x5
];
var BULLETS = [
  "Breathable mesh upper keeps feet cool\nLightweight sole for long runs\nDurable rubber outsole",
  "One bullet only",
  "",
];
var ATTRS = [
  { brand: "Velocity", color: "Navy / Amber", size: "US 9" },
  { brand: "", color: "Navy / Amber", size: "US 9" },
];
var BACKGROUNDS = [
  { sampleCount: 500, purePct: 100, nearPct: 0, offPct: 0, offMinChannel: 255 },
  { sampleCount: 500, purePct: 60, nearPct: 39, offPct: 1, offMinChannel: 250 },
  { sampleCount: 500, purePct: 0, nearPct: 0, offPct: 100, offMinChannel: 150 },
  { sampleCount: 0 },
];
var FILLS = [
  { measured: true, fillPct: 90, method: "test" },
  { measured: true, fillPct: 84.5, method: "test" },
  { measured: true, fillPct: 83.9, method: "test" },
  { measured: false, reason: "test" },
];
var OVERLAYS = [
  { method: "ocr", found: false, text: "" },
  { method: "ocr", found: true, text: "50% OFF", count: 100, region: "top-left" },
  { method: "skipped", found: false, skipReason: "test" },
  { method: "unavailable", found: false },
];
var SIZES = [2000, 900, 400];
var FORMATS = [
  { format: "JPEG", colorMode: "RGB" },
  { format: "GIF", colorMode: "RGB" },
  { format: "JPEG", colorMode: "CMYK" },
  { format: "UNKNOWN", colorMode: "RGB" },
];

var RULE_IDS = Rules.revenueOrder.slice();
var RULE_BY_ID = {};
Rules.rules.forEach(function (r) {
  RULE_BY_ID[r.id] = r;
});

/* P1. No false PASS, no false FAIL, per rule, over the whole model.
 * P3. Score and total are counts.
 * P4. Overall is FAIL iff a blocker FAIL or any UNMEASURED exists.
 * P5. Every verdict names its rule and its fix.
 * P6. The rules version is stamped. */
var totalRuns = 0;
var compliantRuns = 0;
TITLES.forEach(function (title) {
  BULLETS.forEach(function (bullets) {
    ATTRS.forEach(function (attrs) {
      BACKGROUNDS.forEach(function (background) {
        FILLS.forEach(function (fill) {
          OVERLAYS.forEach(function (overlay) {
            SIZES.forEach(function (size) {
              FORMATS.forEach(function (fmt) {
                var input = {
                  title: title,
                  bullets: bullets,
                  attrs: attrs,
                  image: {
                    background: background,
                    fill: fill,
                    overlay: overlay,
                    width: size,
                    height: size,
                    format: fmt.format,
                    colorMode: fmt.colorMode,
                  },
                };
                var audit;
                try {
                  audit = Engine.runAudit(input);
                } catch (e) {
                  fail("P7", "runAudit threw on " + JSON.stringify(input) + ": " + e.message);
                  return;
                }
                totalRuns++;
                var byId = {};
                audit.verdicts.forEach(function (v) {
                  byId[v.ruleId] = v;
                });
                RULE_IDS.forEach(function (id) {
                  var expected = specVerdict(id, input);
                  var got = byId[id];
                  check(
                    "P1",
                    got.status === expected.status,
                    id +
                      " expected " +
                      expected.status +
                      " got " +
                      got.status +
                      " for " +
                      JSON.stringify(input)
                  );
                  if (expected.status === "FAIL") {
                    check(
                      "P1",
                      got.severity === expected.severity,
                      id +
                        " expected severity " +
                        expected.severity +
                        " got " +
                        got.severity
                    );
                  }
                  /* P5: the verdict names its rule and its fix. */
                  var rule = RULE_BY_ID[id];
                  check("P5", got.name === rule.name, id + " name mismatch");
                  check("P5", got.fix === rule.fix, id + " fix mismatch");
                  check(
                    "P5",
                    typeof got.evidence === "string" && got.evidence.length > 0,
                    id + " empty evidence"
                  );
                });
                var measured = audit.verdicts.filter(function (v) {
                  return v.status !== "UNMEASURED";
                });
                var passed = measured.filter(function (v) {
                  return v.status === "PASS";
                });
                check("P3", audit.score === passed.length, "score " + audit.score + " != PASS count " + passed.length);
                check("P3", audit.total === measured.length, "total " + audit.total + " != measured count " + measured.length);
                var blockerFail = audit.verdicts.some(function (v) {
                  return v.status === "FAIL" && v.severity === "blocker";
                });
                var anyUnmeasured = audit.verdicts.some(function (v) {
                  return v.status === "UNMEASURED";
                });
                check(
                  "P4",
                  audit.overall === (blockerFail || anyUnmeasured ? "FAIL" : "PASS"),
                  "overall " + audit.overall + " with blockerFail=" + blockerFail + " unmeasured=" + anyUnmeasured
                );
                check("P6", audit.rulesVersion === Rules.version, "rulesVersion " + audit.rulesVersion);
                check("P6", audit.snapshotDate === Rules.snapshotDate, "snapshotDate " + audit.snapshotDate);
                /* P2: the fully compliant input passes overall. */
                var allPass = RULE_IDS.every(function (id) {
                  return specVerdict(id, input).status === "PASS";
                });
                if (allPass) {
                  compliantRuns++;
                  check("P2", audit.overall === "PASS", "compliant input overall " + audit.overall);
                  check("P2", audit.score === audit.total, "compliant input score " + audit.score + " != total " + audit.total);
                }
              });
            });
          });
        });
      });
    });
  });
});

/* P2 (existence): at least one fully compliant input exists in the model. */
check("P2", compliantRuns > 0, "no fully compliant input in the model");

/* P7. Hostile inputs: the engine always returns, never throws. */
[
  {},
  { title: "", bullets: "", attrs: {} },
  { title: null, bullets: null, attrs: null, image: null },
  { title: "x", image: { width: 0, height: 0 } },
  { title: "x".repeat(500), bullets: "a\n".repeat(200) },
].forEach(function (input, i) {
  try {
    Engine.runAudit(input);
    checks++;
  } catch (e) {
    fail("P7", "hostile input " + i + " threw: " + e.message);
  }
});

/* ------------------------------------------------------------ pixels */
/* P8. Pixel measurement on synthetic images with hand-computed answers.
 * Level: sampled. */

function makeImage(w, h, paint) {
  var data = new Uint8ClampedArray(w * h * 4);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      var c = paint(x, y);
      var i = (y * w + x) * 4;
      data[i] = c[0];
      data[i + 1] = c[1];
      data[i + 2] = c[2];
      data[i + 3] = 255;
    }
  }
  return { width: w, height: h, data: data };
}
var WHITE = [255, 255, 255];
var BLACK = [0, 0, 0];
var BEIGE = [200, 180, 150];
var RED = [255, 0, 0];

/* 1. Pure white 100x100: every sampled background pixel is pure. */
var bgPure = Measure.sampleBackground(makeImage(100, 100, function () { return WHITE; }), [], 0.08);
check("P8", bgPure.sampleCount > 0, "pure white sampleCount " + bgPure.sampleCount);
check("P8", bgPure.purePct === 100, "pure white purePct " + bgPure.purePct);
check("P8", bgPure.offPct === 0, "pure white offPct " + bgPure.offPct);

/* 2. Left half white, right half beige, split at x=50 (a stride
 * multiple, so the sampled columns split exactly 50/50): offPct 50,
 * purePct 50. Hand-computed in the checker notes. */
var bgHalf = Measure.sampleBackground(
  makeImage(100, 100, function (x) { return x < 50 ? WHITE : BEIGE; }),
  [], 0.08
);
check("P8", bgHalf.offPct === 50, "half beige offPct " + bgHalf.offPct + " expected 50");
check("P8", bgHalf.purePct === 50, "half beige purePct " + bgHalf.purePct + " expected 50");

/* 3. White 100x100 with a black 80x80 square centred (x 10-89, y 10-89):
 * the subject bbox is 80x80, so fill is exactly 80%. */
var subj = Measure.segmentSubject(
  makeImage(100, 100, function (x, y) {
    return x >= 10 && x < 90 && y >= 10 && y < 90 ? BLACK : WHITE;
  }),
  600, []
);
check("P8", subj.measured === true, "subject measured " + subj.measured);
check("P8", subj.fillPct === 80, "subject fillPct " + subj.fillPct + " expected 80");

/* 4. All-white frame: no product to separate, so unmeasured, not a guess. */
var subjEmpty = Measure.segmentSubject(makeImage(100, 100, function () { return WHITE; }), 600, []);
check("P8", subjEmpty.measured === false, "all-white subject measured " + subjEmpty.measured);
check("P8", subjEmpty.fillPct === 0, "all-white subject fillPct " + subjEmpty.fillPct);

/* 5. Overlay pixel scan: clean white reads nothing. */
var scanClean = Measure.overlayPixelScan(makeImage(100, 100, function () { return WHITE; }));
check("P8", scanClean.found === false, "clean scan found " + scanClean.found);
check("P8", scanClean.count === 0, "clean scan count " + scanClean.count);

/* 6. Red 20x20 square in the top-left corner: the 18px corner is
 * sampled at stride 2, so 9x9 = 81 saturated sample points. */
var scanBadge = Measure.overlayPixelScan(
  makeImage(100, 100, function (x, y) {
    return x < 20 && y < 20 ? RED : WHITE;
  })
);
check("P8", scanBadge.found === true, "badge scan found " + scanBadge.found);
check("P8", scanBadge.count === 81, "badge scan count " + scanBadge.count + " expected 81");
check("P8", scanBadge.region === "top-left corner", "badge scan region " + scanBadge.region);

/* 7. Overlay regions: the same red square is one region, 400 pixels,
 * top-left corner. Clean white has none. */
var regionsBadge = Measure.findOverlayRegions(
  makeImage(100, 100, function (x, y) {
    return x < 20 && y < 20 ? RED : WHITE;
  })
);
check("P8", regionsBadge.length === 1, "badge regions " + regionsBadge.length + " expected 1");
check("P8", regionsBadge.length === 1 && regionsBadge[0].pixels === 400, "badge region pixels " + (regionsBadge[0] && regionsBadge[0].pixels) + " expected 400");
check("P8", regionsBadge.length === 1 && regionsBadge[0].corner === "top-left", "badge region corner " + (regionsBadge[0] && regionsBadge[0].corner));
var regionsClean = Measure.findOverlayRegions(makeImage(100, 100, function () { return WHITE; }));
check("P8", regionsClean.length === 0, "clean regions " + regionsClean.length + " expected 0");

/* ------------------------------------------------------------ report */
console.log("Property checker: Suppression Rescue Audit");
console.log("Engine model: " + totalRuns + " inputs enumerated (exhaustive over the bounded model)");
console.log("Compliant inputs in the model: " + compliantRuns);
console.log("Pixel checks: sampled, 8 hand-computed answers");
console.log("Checks run: " + checks);
if (failures.length === 0) {
  console.log("RESULT: PASS. Every property holds.");
  process.exit(0);
}
console.log("RESULT: FAIL. " + failures.length + " failed check(s):");
failures.slice(0, 20).forEach(function (f) {
  console.log("  " + f);
});
if (failures.length > 20) console.log("  ... and " + (failures.length - 20) + " more");
process.exit(1);
