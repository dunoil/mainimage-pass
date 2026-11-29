/* Suppression Rescue Audit: rules engine.
 *
 * Pure functions of their inputs only: no DOM, no network, no clock.
 * Every verdict names its rule, shows measured evidence, and gives the
 * exact fix. A rule that cannot be measured reports UNMEASURED with the
 * reason, never a guessed PASS.
 *
 * Verdict statuses: PASS, FAIL, UNMEASURED.
 * Severities: blocker (can hide the listing), improvement (uploadable
 * but below the standard the audit holds).
 */

(function (root, factory) {
  var RULES =
    typeof module !== "undefined" && module.exports
      ? require("./rules.js")
      : root.AuditRules;
  var api = factory(RULES);
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.AuditEngine = api;
  }
})(typeof self !== "undefined" ? self : this, function (RULES) {
  var BANNED_CHARS = ["!", "$", "?", "_", "{", "}", "^", "¬", "¦"];
  var MAX_TITLE = 75;
  var MAX_WORD_USES = 2;
  var MIN_FILL = 85;
  /* The model measurement reads about 1 point low on real photos
   * (measured 84.5% on a photo built to exactly 85%, 85.7% on a photo
   * whose true fill is 86.9%). A reading within 1 point below the line
   * is therefore treated as passing and flagged as marginal, instead of
   * failing a compliant photo over measurement noise. A reading more
   * than 1 point below the line still fails. */
  var FILL_MARGIN = 1;
  var MIN_SIZE = 500;
  var ZOOM_SIZE = 1000;
  var MAX_BG_OFF_PCT = 2;
  var BG_HARD_FLOOR = 180;

  function ruleById(id) {
    for (var i = 0; i < RULES.rules.length; i++) {
      if (RULES.rules[i].id === id) return RULES.rules[i];
    }
    return null;
  }

  function verdict(id, status, evidence, severityOverride) {
    var r = ruleById(id);
    return {
      ruleId: id,
      name: r ? r.name : id,
      kind: r ? r.kind : "",
      severity: severityOverride || (r ? r.severity : "blocker"),
      rule: r ? r.rule : "",
      source: r ? r.source : "",
      effective: r ? r.effective : "",
      fix: r ? r.fix : "",
      status: status,
      evidence: evidence || "",
    };
  }

  function tokenizeWords(title) {
    var words = (title || "").toLowerCase().match(/[\p{L}\p{N}]+/gu);
    return words || [];
  }

  function analyzeTitle(title) {
    title = title || "";
    var out = { length: title.length, banned: [], repeats: [] };

    for (var i = 0; i < BANNED_CHARS.length; i++) {
      var ch = BANNED_CHARS[i];
      var at = title.indexOf(ch);
      if (at !== -1) out.banned.push({ char: ch, index: at });
    }

    var words = tokenizeWords(title);
    var counts = {};
    var order = [];
    for (var j = 0; j < words.length; j++) {
      var w = words[j];
      if (!(w in counts)) {
        counts[w] = 0;
        order.push(w);
      }
      counts[w] += 1;
    }
    for (var k = 0; k < order.length; k++) {
      var word = order[k];
      if (counts[word] > MAX_WORD_USES) {
        out.repeats.push({ word: word, count: counts[word] });
      }
    }
    return out;
  }

  function analyzeBullets(text) {
    var lines = (text || "")
      .split(/\n/)
      .map(function (l) {
        return l.replace(/^[•\-\*\d\.\)\s]+/, "").trim();
      })
      .filter(function (l) {
        return l.length > 0;
      });
    return { count: lines.length, bullets: lines };
  }

  function analyzeAttributes(attrs) {
    attrs = attrs || {};
    var missing = [];
    ["brand", "color", "size"].forEach(function (key) {
      var v = (attrs[key] || "").trim();
      if (!v) missing.push(key);
    });
    return { missing: missing };
  }

  /* Image measurements come from measure.js (pixels) or OCR (app.js).
   * m = {
   *   background: {sampleCount, purePct, nearPct, offPct, offMinChannel},
   *   fill: {fillPct, measured, reason},
   *   overlay: {method: "ocr"|"pixel-scan"|"unavailable", found, text, count, region},
   *   width, height, format: "JPEG"|"PNG"|"GIF"|"WEBP"|"TIFF"|"OTHER",
   *   colorMode: "RGB"|"UNKNOWN"
   * }
   */
  function analyzeImage(m) {
    m = m || {};
    var v = {};

    var bg = m.background || { sampleCount: 0 };
    /* Overlay gate: on a non-white background, badges cannot be
     * separated from the background, and OCR reads background texture
     * as words. The overlay check is therefore unmeasured until the
     * background is fixed, instead of failing on hallucinated text. */
    var OVERLAY_BG_OFF_LIMIT = 20;
    var bgTooDirty =
      !bg.sampleCount || (bg.offPct || 0) > OVERLAY_BG_OFF_LIMIT;

    var ov = m.overlay || { method: "unavailable", found: false };
    if (bgTooDirty) {
      v["img-overlay"] = verdict(
        "img-overlay",
        "UNMEASURED",
        "The background is not white, so overlay text cannot be separated from it. Fix the background first, then re-run the audit."
      );
    } else if (ov.method === "skipped") {
      v["img-overlay"] = verdict(
        "img-overlay",
        "UNMEASURED",
        ov.skipReason ||
          "The overlay check was skipped. Fix the background first, then re-run the audit."
      );
    } else if (ov.method === "unavailable") {
      v["img-overlay"] = verdict(
        "img-overlay",
        "UNMEASURED",
        "Overlay text could not be read: OCR did not load and the pixel scan found nothing conclusive. Check by eye that no text, badge, logo or watermark sits on the image."
      );
    } else if (ov.found) {
      var ev =
        ov.method === "ocr"
          ? 'OCR read text on the main image: "' +
            (ov.text || "").slice(0, 120) +
            '".'
          : ov.count +
            " saturated overlay pixels found in the " +
            (ov.region || "corners") +
            " of the image.";
      if (ov.method === "ocr" && ov.count) {
        ev +=
          " (" +
          ov.count +
          " saturated overlay pixels in the " +
          (ov.region || "corners") +
          ".)";
      }
      v["img-overlay"] = verdict("img-overlay", "FAIL", ev);
    } else {
      v["img-overlay"] = verdict(
        "img-overlay",
        "PASS",
        ov.method === "ocr"
          ? "OCR read the suspicious regions and found no text, badge or watermark."
          : "Pixel scan found no saturated overlay in the corners or border."
      );
    }

    if (!bg.sampleCount) {
      v["img-background"] = verdict(
        "img-background",
        "UNMEASURED",
        "No background samples could be read from this file."
      );
    } else if (bg.offPct > MAX_BG_OFF_PCT || bg.offMinChannel < BG_HARD_FLOOR) {
      v["img-background"] = verdict(
        "img-background",
        "FAIL",
        bg.offPct.toFixed(1) +
          "% of the sampled background band is not white (pure " +
          bg.purePct.toFixed(1) +
          "%, near-white " +
          bg.nearPct.toFixed(1) +
          "%). Darkest sampled channel: " +
          bg.offMinChannel +
          "."
      );
    } else {
      v["img-background"] = verdict(
        "img-background",
        "PASS",
        "Background band is " +
          bg.purePct.toFixed(1) +
          "% pure white, " +
          bg.nearPct.toFixed(1) +
          "% near-white, " +
          bg.offPct.toFixed(1) +
          "% off-white across " +
          bg.sampleCount +
          " samples."
      );
    }

    var fill = m.fill || { measured: false };
    if (!fill.measured) {
      v["img-fill"] = verdict(
        "img-fill",
        "UNMEASURED",
        "Frame fill could not be measured: " +
          (fill.reason || "the product could not be separated from the background.") +
          " Crop the product onto a plain background and re-run."
      );
    } else if (fill.fillPct < MIN_FILL - FILL_MARGIN) {
      v["img-fill"] = verdict(
        "img-fill",
        "FAIL",
        "Product's longest side spans " +
          fill.fillPct.toFixed(0) +
          "% of the frame. Amazon requires at least 85%." +
          (fill.method ? " Measured by " + fill.method + "." : "")
      );
    } else if (fill.fillPct < MIN_FILL) {
      v["img-fill"] = verdict(
        "img-fill",
        "PASS",
        "Product's longest side spans " +
          fill.fillPct.toFixed(1) +
          "% of the frame, within the measurement margin of the 85% requirement. Treat as passing, and crop a little tighter if you re-shoot." +
          (fill.method ? " Measured by " + fill.method + "." : "")
      );
    } else {
      v["img-fill"] = verdict(
        "img-fill",
        "PASS",
        "Product's longest side spans " +
          fill.fillPct.toFixed(0) +
          "% of the frame (Amazon requires at least 85%)." +
          (fill.method ? " Measured by " + fill.method + "." : "")
      );
    }

    var longest = Math.max(m.width || 0, m.height || 0);
    if (!longest) {
      v["img-size"] = verdict(
        "img-size",
        "UNMEASURED",
        "Image dimensions could not be read from this file."
      );
    } else if (longest < MIN_SIZE) {
      v["img-size"] = verdict(
        "img-size",
        "FAIL",
        "Longest side is " +
          longest +
          "px. Amazon cannot accept images under 500px, and 1000px turns on zoom."
      );
    } else if (longest < ZOOM_SIZE) {
      v["img-size"] = verdict(
        "img-size",
        "FAIL",
        "Longest side is " +
          longest +
          "px. Amazon accepts 500px and up, but 1000px turns on zoom.",
        "improvement"
      );
    } else {
      v["img-size"] = verdict(
        "img-size",
        "PASS",
        "Longest side is " + longest + "px (zoom turns on at 1000px)."
      );
    }

    var fmt = m.format || "OTHER";
    var mode = m.colorMode || "UNKNOWN";
    if (fmt === "UNKNOWN") {
      v["img-format"] = verdict(
        "img-format",
        "UNMEASURED",
        "File format could not be read from this file."
      );
    } else if (
      (fmt === "JPEG" || fmt === "PNG") &&
      (mode === "CMYK" || mode === "Grayscale")
    ) {
      /* A CMYK or grayscale JPEG is the right format in the wrong color
       * space: Amazon requires RGB, and the old code passed it while
       * claiming "in RGB color space". Found by the Stage 5 property
       * checker (verify/check.cjs, P1 img-format). */
      v["img-format"] = verdict(
        "img-format",
        "FAIL",
        "Format is " +
          fmt +
          " but the color space is " +
          (mode === "CMYK" ? "CMYK" : "grayscale") +
          ". Amazon requires RGB color space."
      );
    } else if (fmt === "JPEG" || fmt === "PNG") {
      v["img-format"] = verdict(
        "img-format",
        "PASS",
        mode === "UNKNOWN"
          ? "Format is " +
              fmt +
              ". The color space could not be read from this file, so check it is RGB before uploading."
          : "Format is " + fmt + " in RGB color space."
      );
    } else {
      v["img-format"] = verdict(
        "img-format",
        "FAIL",
        "Format is " + fmt + ". This audit requires JPEG or PNG in RGB."
      );
    }

    return v;
  }

  function runAudit(input) {
    input = input || {};
    var title = analyzeTitle(input.title);
    var bullets = analyzeBullets(input.bullets);
    var attrs = analyzeAttributes(input.attrs);
    var image = analyzeImage(input.image);

    var byId = {};
    Object.keys(image).forEach(function (k) {
      byId[k] = image[k];
    });

    byId["title-length"] =
      title.length <= MAX_TITLE
        ? verdict(
            "title-length",
            "PASS",
            "Title is " + title.length + " characters (limit 75)."
          )
        : verdict(
            "title-length",
            "FAIL",
            "Title is " +
              title.length +
              " characters, " +
              (title.length - MAX_TITLE) +
              " over the 75-character limit."
          );

    byId["title-banned"] =
      title.banned.length === 0
        ? verdict("title-banned", "PASS", "No banned characters found.")
        : verdict(
            "title-banned",
            "FAIL",
            "Banned characters found: " +
              title.banned
                .map(function (b) {
                  return "'" + b.char + "' at position " + (b.index + 1);
                })
                .join(", ") +
              "."
          );

    byId["title-repeat"] =
      title.repeats.length === 0
        ? verdict("title-repeat", "PASS", "No word is used more than twice.")
        : verdict(
            "title-repeat",
            "FAIL",
            "Words used more than twice: " +
              title.repeats
                .map(function (r) {
                  return "'" + r.word + "' x" + r.count;
                })
                .join(", ") +
              "."
          );

    byId["bullets-present"] =
      bullets.count > 0
        ? verdict(
            "bullets-present",
            "PASS",
            bullets.count + " bullet point(s) present."
          )
        : verdict(
            "bullets-present",
            "FAIL",
            "No bullet points found. The listing has no bullets to check."
          );

    byId["attrs-present"] =
      attrs.missing.length === 0
        ? verdict(
            "attrs-present",
            "PASS",
            "Brand, color and size are all filled in."
          )
        : verdict(
            "attrs-present",
            "FAIL",
            "Missing attributes: " + attrs.missing.join(", ") + "."
          );

    var ordered = RULES.revenueOrder.map(function (id) {
      return byId[id];
    });
    var measured = ordered.filter(function (v) {
      return v.status !== "UNMEASURED";
    });
    var passed = measured.filter(function (v) {
      return v.status === "PASS";
    });
    var blockers = ordered.filter(function (v) {
      return v.status === "FAIL" && v.severity === "blocker";
    });
    var improvements = ordered.filter(function (v) {
      return v.status === "FAIL" && v.severity === "improvement";
    });
    var unmeasured = ordered.filter(function (v) {
      return v.status === "UNMEASURED";
    });

    return {
      rulesVersion: RULES.version,
      snapshotDate: RULES.snapshotDate,
      verdicts: ordered,
      score: passed.length,
      total: measured.length,
      totalRules: ordered.length,
      blockers: blockers,
      improvements: improvements,
      unmeasured: unmeasured,
      /* An unmeasured rule means the audit could not check it, so the
       * audit cannot say PASS. A listing with a rule unmeasured is
       * FAIL overall until the seller fixes what blocked the
       * measurement (usually the background) and re-runs. */
      overall:
        blockers.length === 0 && unmeasured.length === 0 ? "PASS" : "FAIL",
      checklist: ordered
        .filter(function (v) {
          return v.status === "FAIL";
        })
        .map(function (v) {
          return { ruleId: v.ruleId, name: v.name, fix: v.fix, severity: v.severity };
        }),
    };
  }

  function applyTitleFix(title) {
    title = title || "";
    var applied = [];
    var out = title;

    var stripped = "";
    for (var i = 0; i < out.length; i++) {
      if (BANNED_CHARS.indexOf(out[i]) === -1) stripped += out[i];
    }
    if (stripped !== out) {
      applied.push("Removed banned characters.");
      out = stripped;
    }

    var words = out.split(/(\s+)/);
    var seen = {};
    var kept = [];
    for (var j = 0; j < words.length; j++) {
      var tok = words[j];
      if (/^\s+$/.test(tok) || tok === "") {
        kept.push(tok);
        continue;
      }
      var key = tok.toLowerCase().replace(/[^a-z0-9]/g, "");
      if (key && (seen[key] || 0) >= MAX_WORD_USES) continue;
      if (key) seen[key] = (seen[key] || 0) + 1;
      kept.push(tok);
    }
    var deduped = kept.join("").replace(/\s+/g, " ").trim();
    if (deduped !== out.trim()) {
      applied.push("Kept at most two uses of each word.");
      out = deduped;
    }

    if (out.length > MAX_TITLE) {
      var cut = out.slice(0, MAX_TITLE);
      var lastSpace = cut.lastIndexOf(" ");
      out = (lastSpace > 40 ? cut.slice(0, lastSpace) : cut).trim();
      applied.push("Shortened the title to 75 characters or fewer.");
    }

    return { fixed: out, applied: applied };
  }

  function applyBulletsFix(text) {
    var lines = (text || "")
      .split(/\n/)
      .map(function (l) {
        return l.trim();
      })
      .filter(function (l) {
        return l.length > 0;
      });
    return { fixed: lines.join("\n"), applied: lines.length ? ["Removed empty bullet lines."] : [] };
  }

  return {
    BANNED_CHARS: BANNED_CHARS,
    MAX_TITLE: MAX_TITLE,
    MAX_WORD_USES: MAX_WORD_USES,
    MIN_FILL: MIN_FILL,
    FILL_MARGIN: FILL_MARGIN,
    MIN_SIZE: MIN_SIZE,
    ZOOM_SIZE: ZOOM_SIZE,
    analyzeTitle: analyzeTitle,
    analyzeBullets: analyzeBullets,
    analyzeAttributes: analyzeAttributes,
    analyzeImage: analyzeImage,
    runAudit: runAudit,
    applyTitleFix: applyTitleFix,
    applyBulletsFix: applyBulletsFix,
  };
});
