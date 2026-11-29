/* Suppression Rescue Audit: audit page logic.
 *
 * Flow: the seller uploads one photo and pastes the title, bullets and
 * attributes. The page measures the ORIGINAL photo on the site's own
 * server (POST /api/audit-measure, numbers only, nothing stored), reads
 * overlay text in the browser with the vendored OCR worker, checks the
 * text rules, and renders the score, the first blocker with its fix,
 * and the full fix checklist in revenue order. Text fixes apply in one
 * click and re-check live. When the server cannot be reached, the page
 * measures in the browser with the tested pixel fallback and says so.
 */

(function () {
  "use strict";

  var $ = function (id) {
    return document.getElementById(id);
  };

  var state = {
    photoFile: null,
    photoName: "",
    canvas: null,
    serverImage: null, // {background, fill} from /api/audit-measure
    ocr: null, // {method, found, text, regions}
    audit: null,
    measuredBy: "", // "server" or "browser"
  };

  var RULE_ORDER = AuditRules.rules.map(function (r) {
    return r.id;
  });

  function ruleMeta(id) {
    for (var i = 0; i < AuditRules.rules.length; i++) {
      if (AuditRules.rules[i].id === id) return AuditRules.rules[i];
    }
    return { id: id, name: id, fix: "" };
  }

  /* ------------------------------------------------------------ progress */
  function setProgress(msg) {
    var p = $("progress");
    p.style.display = "block";
    p.textContent = "> " + msg;
  }

  function hideProgress() {
    $("progress").style.display = "none";
  }

  /* ------------------------------------------------------------ photo in */
  function loadPhotoFile(file) {
    if (!file) return;
    if (!/image\/(jpeg|png)/.test(file.type)) {
      setProgress("That file is not a JPG or PNG. Choose a JPG or PNG photo.");
      return;
    }
    state.photoFile = file;
    state.photoName = file.name;
    var url = URL.createObjectURL(file);
    var img = new Image();
    img.onload = function () {
      var c = document.createElement("canvas");
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      c.getContext("2d").drawImage(img, 0, 0);
      state.canvas = c;
      var prev = $("preview");
      prev.src = url;
      prev.style.display = "block";
      $("previewName").textContent =
        file.name + "  " + img.naturalWidth + "x" + img.naturalHeight + "px";
      $("runBtn").disabled = false;
      hideProgress();
    };
    img.onerror = function () {
      setProgress("That photo could not be read. Try a different JPG or PNG.");
    };
    img.src = url;
  }

  function canvasImageData(canvas, maxDim) {
    var scale = Math.min(1, maxDim / Math.max(canvas.width, canvas.height));
    var w = Math.max(8, Math.round(canvas.width * scale));
    var h = Math.max(8, Math.round(canvas.height * scale));
    var c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    var x = c.getContext("2d");
    x.drawImage(canvas, 0, 0, w, h);
    return { img: x.getImageData(0, 0, w, h), w: w, h: h };
  }

  /* ------------------------------------------------------- server measure */
  function measureOnServer(file) {
    var fd = new FormData();
    fd.append("photo", file);
    return fetch("/api/audit-measure", { method: "POST", body: fd }).then(
      function (res) {
        if (!res.ok) throw new Error("server returned " + res.status);
        return res.json();
      }
    );
  }

  /* ------------------------------------------------------- browser fallback */
  function measureInBrowser(canvas) {
    var full = canvasImageData(canvas, 800);
    var regions = AuditMeasure.findOverlayRegions(full.img);
    var fill = AuditMeasure.segmentSubject(full.img, 600, []);
    var subjBox =
      fill.measured && fill.bbox
        ? [
            {
              x0: (fill.bbox.x * full.w) / fill.bbox.gridW,
              y0: (fill.bbox.y * full.h) / fill.bbox.gridH,
              x1: ((fill.bbox.x + fill.bbox.w) * full.w) / fill.bbox.gridW,
              y1: ((fill.bbox.y + fill.bbox.h) * full.h) / fill.bbox.gridH,
            },
          ]
        : [];
    var bg = AuditMeasure.sampleBackground(full.img, subjBox);
    return {
      background: bg,
      fill: {
        fillPct: fill.fillPct,
        measured: fill.measured,
        reason: fill.reason,
        method: "the browser pixel fallback (flood fill)",
      },
      width: canvas.width,
      height: canvas.height,
      format: "JPEG",
      colorMode: "RGB",
    };
  }

  /* ------------------------------------------------------------- overlay */
  function buildOverlay(ocrRes) {
    if (ocrRes.method === "skipped") {
      return {
        method: "skipped",
        found: false,
        text: "",
        count: 0,
        region: "",
        skipReason: ocrRes.skipReason || "",
      };
    }
    var regionPixels = ocrRes.regions.reduce(function (s, r) {
      return s + r.pixels;
    }, 0);
    var regionCorner = ocrRes.regions.length
      ? ocrRes.regions[0].corner
      : "";
    if (ocrRes.method === "unavailable") {
      return regionPixels > 100
        ? {
            method: "pixel-scan",
            found: true,
            text: "",
            count: regionPixels,
            region: regionCorner + " corner",
          }
        : {
            method: "unavailable",
            found: false,
            text: "",
            count: regionPixels,
            region: regionCorner,
          };
    }
    return {
      method: "ocr",
      found: ocrRes.found,
      text: ocrRes.text,
      count: regionPixels,
      region: regionCorner + " corner",
    };
  }

  /* ----------------------------------------------------------------- run */
  function runAudit() {
    if (!state.canvas) {
      setProgress("Upload a photo first.");
      return;
    }
    $("runBtn").disabled = true;
    $("results").style.display = "none";
    setProgress("Measuring your photo on our server...");

    var serverP = measureOnServer(state.photoFile)
      .then(function (m) {
        state.measuredBy = "server";
        state.serverImage = m;
        return {
          background: m.background,
          fill: {
            fillPct: m.fill.fillPct,
            measured: m.fill.measured,
            reason: m.fill.reason,
            method: "the server model (" + m.method + ")",
          },
          width: m.width,
          height: m.height,
          format: m.format,
          colorMode: m.colorMode,
        };
      })
      .catch(function () {
        state.measuredBy = "browser";
        state.serverImage = null;
        state.lastBrowserImage = measureInBrowser(state.canvas);
        return state.lastBrowserImage;
      });

    serverP
      .then(function (image) {
        /* Overlay gate: on a non-white background the region finder
         * flags background texture and OCR reads it as words. Skip the
         * overlay read until the background is fixed; the engine marks
         * the rule unmeasured with the same reason. */
        var bgTooDirty =
          !image.background.sampleCount ||
          (image.background.offPct || 0) > 20;
        if (bgTooDirty) {
          setProgress("Background is not white, so the overlay check is skipped until the background is fixed...");
          return {
            image: image,
            ocr: {
              method: "skipped",
              found: false,
              text: "",
              regions: [],
              skipReason:
                "The background is not white, so overlay text cannot be separated from it. Fix the background first, then re-run the audit.",
            },
          };
        }
        setProgress("Reading text on the photo (badges, stamps, watermarks)...");
        var full = canvasImageData(state.canvas, 800);
        return AuditOCR.readOverlay(state.canvas, full.img, AuditMeasure).then(
          function (ocrRes) {
            return { image: image, ocr: ocrRes };
          }
        );
      })
      .then(function (parts) {
        setProgress("Checking the title, bullets and attributes...");
        state.ocr = parts.ocr;
        var audit = AuditEngine.runAudit({
          title: $("titleInput").value,
          bullets: $("bulletsInput").value,
          attrs: {
            brand: $("brandInput").value,
            color: $("colorInput").value,
            size: $("sizeInput").value,
          },
          image: {
            background: parts.image.background,
            fill: parts.image.fill,
            overlay: buildOverlay(parts.ocr),
            width: parts.image.width,
            height: parts.image.height,
            format: parts.image.format,
            colorMode: parts.image.colorMode,
          },
        });
        state.audit = audit;
        hideProgress();
        renderResults();
        $("runBtn").disabled = false;
      })
      .catch(function (e) {
        setProgress(
          "The audit could not run: " + (e && e.message ? e.message : e)
        );
        $("runBtn").disabled = false;
      });
  }

  /* -------------------------------------------------------- text re-check */
  function recheckText() {
    if (!state.audit) return;
    var image = state.serverImage
      ? {
          background: state.serverImage.background,
          fill: {
            fillPct: state.serverImage.fill.fillPct,
            measured: state.serverImage.fill.measured,
            reason: state.serverImage.fill.reason,
            method: "the server model (" + state.serverImage.method + ")",
          },
          width: state.serverImage.width,
          height: state.serverImage.height,
          format: state.serverImage.format,
          colorMode: state.serverImage.colorMode,
        }
      : state.lastBrowserImage;
    state.audit = AuditEngine.runAudit({
      title: $("titleInput").value,
      bullets: $("bulletsInput").value,
      attrs: {
        brand: $("brandInput").value,
        color: $("colorInput").value,
        size: $("sizeInput").value,
      },
      image: {
        background: image.background,
        fill: image.fill,
        overlay: buildOverlay(state.ocr),
        width: image.width,
        height: image.height,
        format: image.format,
        colorMode: image.colorMode,
      },
    });
    renderResults();
  }

  /* -------------------------------------------------------------- render */
  function sortedVerdicts() {
    return state.audit.verdicts.slice().sort(function (a, b) {
      return RULE_ORDER.indexOf(a.ruleId) - RULE_ORDER.indexOf(b.ruleId);
    });
  }

  function renderResults() {
    var audit = state.audit;
    var box = $("results");
    box.style.display = "block";

    $("stampLine").textContent =
      "Rules version " +
      AuditRules.version +
      " (snapshot " +
      AuditRules.snapshotDate +
      ")  |  Measured " +
      (state.measuredBy === "server"
        ? "on our server, nothing stored"
        : "in your browser, the server could not be reached") +
      "  |  Photo: " +
      state.photoName;

    /* Gauge: count the score up. */
    var target = audit.score;
    var total = audit.total;
    var gaugeNum = $("gaugeNum");
    var gaugeBar = $("gaugeBar");
    var start = null;
    function tick(ts) {
      if (start === null) start = ts;
      var p = Math.min(1, (ts - start) / 600);
      var n = Math.round(target * p);
      gaugeNum.textContent = n + "/" + total;
      gaugeBar.style.width = (n / total) * 100 + "%";
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
    var overall = $("overall");
    overall.textContent = audit.overall;
    overall.className = "overall " + audit.overall;
    gaugeBar.className = "gauge-fill " + audit.overall;

    /* Hero: the first thing that blocks the listing, named first, with
     * its fix. A rule that could not be measured blocks too: the audit
     * cannot say the listing is ready until it is measured. */
    var verdicts = sortedVerdicts();
    var blockers = verdicts.filter(function (v) {
      return v.status === "FAIL" || v.status === "UNMEASURED";
    });
    var hero = $("hero");
    if (blockers.length) {
      var first = blockers[0];
      var meta = ruleMeta(first.ruleId);
      hero.style.display = "block";
      var kind =
        first.status === "UNMEASURED"
          ? "COULD NOT CHECK"
          : first.severity === "improvement"
            ? "IMPROVEMENT"
            : "BLOCKER";
      $("heroKicker").textContent =
        kind + " 1 OF " + blockers.length + "  |  FIX THIS FIRST";
      $("heroRule").textContent = meta.name;
      $("heroEvidence").textContent = first.evidence;
      $("heroFix").textContent = meta.fix;
      var apply = $("heroApply");
      var applyFor =
        first.status === "FAIL" ? applyTarget(first.ruleId) : null;
      if (applyFor) {
        apply.style.display = "inline-block";
        apply.textContent = applyFor.label;
        apply.onclick = function () {
          applyFor.run();
        };
      } else {
        apply.style.display = "none";
      }
    } else {
      hero.style.display = "block";
      $("heroKicker").textContent = "ALL CLEAR";
      $("heroRule").textContent = "No blockers found. This listing is ready to upload.";
      $("heroEvidence").textContent =
        audit.score + " of " + audit.total + " rules pass. " +
        "Fix the improvements below before you upload, and keep this report for your records.";
      $("heroFix").textContent = "";
      $("heroApply").style.display = "none";
    }

    /* Checklist, in revenue order. */
    var list = $("checklist");
    list.innerHTML = "";
    verdicts.forEach(function (v) {
      var meta = ruleMeta(v.ruleId);
      var row = document.createElement("div");
      row.className = "check-row " + v.status;
      var badge = document.createElement("span");
      badge.className = "check-badge " + v.status;
      badge.textContent = v.status;
      var body = document.createElement("div");
      body.className = "check-body";
      var name = document.createElement("div");
      name.className = "check-name";
      name.textContent = meta.name;
      var ev = document.createElement("div");
      ev.className = "check-evidence";
      ev.textContent = v.evidence;
      var fix = document.createElement("div");
      fix.className = "check-fix";
      fix.textContent = "Fix: " + meta.fix;
      body.appendChild(name);
      body.appendChild(ev);
      body.appendChild(fix);
      row.appendChild(badge);
      row.appendChild(body);
      var applyFor = v.status === "FAIL" ? applyTarget(v.ruleId) : null;
      if (applyFor) {
        var btn = document.createElement("button");
        btn.className = "apply-btn";
        btn.type = "button";
        btn.textContent = applyFor.label;
        btn.onclick = function () {
          applyFor.run();
        };
        row.appendChild(btn);
      }
      list.appendChild(row);
    });

    /* Honest limits. */
    var limits = $("limits");
    limits.innerHTML = "";
    AuditRules.honestLimits.forEach(function (l) {
      var li = document.createElement("li");
      li.textContent = l;
      limits.appendChild(li);
    });

    box.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /* ----------------------------------------------------------- apply fixes */
  function applyTarget(ruleId) {
    if (
      ruleId === "title-length" ||
      ruleId === "title-banned" ||
      ruleId === "title-repeat"
    ) {
      return {
        label: "Apply fix",
        run: function () {
          var res = AuditEngine.applyTitleFix($("titleInput").value);
          $("titleInput").value = res.fixed;
          recheckText();
          setProgress(
            res.applied.length
              ? "Applied: " + res.applied.join(" ")
              : "The title is already fixed."
          );
          setTimeout(hideProgress, 2500);
        },
      };
    }
    if (ruleId === "bullets-present") {
      return {
        label: "Insert starter bullets",
        run: function () {
          var cur = $("bulletsInput").value.trim();
          if (!cur) {
            $("bulletsInput").value =
              "Benefit 1: replace this line with the main benefit\nBenefit 2: replace this line with the second benefit\nBenefit 3: replace this line with the third benefit";
          } else {
            var res = AuditEngine.applyBulletsFix(cur);
            $("bulletsInput").value = res.fixed;
          }
          $("bulletsInput").focus();
          recheckText();
          setProgress("Starter bullets added. Replace each line with a real benefit, then re-run.");
          setTimeout(hideProgress, 3000);
        },
      };
    }
    if (ruleId === "attrs-present") {
      return {
        label: "Fill in the missing field",
        run: function () {
          var first =
            !$("brandInput").value.trim()
              ? $("brandInput")
              : !$("colorInput").value.trim()
                ? $("colorInput")
                : $("sizeInput");
          first.focus();
          setProgress("Fill in the highlighted field, then re-run the audit.");
          setTimeout(hideProgress, 3000);
        },
      };
    }
    if (ruleId === "img-overlay") {
      return {
        label: "Remove it with MainImage Pass",
        run: function () {
          window.location.href = "/#tool";
        },
      };
    }
    return null;
  }

  /* -------------------------------------------------------------- report */
  function reportHtml() {
    var audit = state.audit;
    var verdicts = sortedVerdicts();
    var rows = verdicts
      .map(function (v) {
        var meta = ruleMeta(v.ruleId);
        return (
          "<tr><td>" +
          v.status +
          "</td><td>" +
          meta.name +
          "</td><td>" +
          v.evidence +
          "</td><td>" +
          meta.fix +
          "</td></tr>"
        );
      })
      .join("");
    var limits = AuditRules.honestLimits
      .map(function (l) {
        return "<li>" + l + "</li>";
      })
      .join("");
    return (
      "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">" +
      "<title>Suppression Rescue Audit: " +
      state.photoName +
      "</title><style>body{font-family:system-ui,Arial,sans-serif;color:#14202b;max-width:760px;margin:32px auto;padding:0 20px;line-height:1.55}h1{font-size:1.5rem}table{border-collapse:collapse;width:100%;margin:16px 0}td,th{border:1px solid #e4eaf0;padding:8px 10px;text-align:left;font-size:.9rem;vertical-align:top}.stamp{color:#5b6b7a;font-size:.85rem}.score{font-size:2.2rem;font-weight:800}</style></head><body>" +
      "<h1>Suppression Rescue Audit</h1>" +
      "<p class=\"stamp\">Photo: " +
      state.photoName +
      "<br>Rules version " +
      AuditRules.version +
      " (snapshot " +
      AuditRules.snapshotDate +
      ")<br>Source: " +
      AuditRules.source +
      "<br>Measured " +
      (state.measuredBy === "server"
        ? "on MainImage's own server; nothing stored"
        : "in the browser; the server could not be reached") +
      "</p>" +
      "<p class=\"score\">" +
      audit.score +
      "/" +
      audit.total +
      " rules pass. Overall: " +
      audit.overall +
      "</p>" +
      "<table><tr><th>Status</th><th>Rule</th><th>What the audit found</th><th>Fix</th></tr>" +
      rows +
      "</table>" +
      "<h2>What this audit cannot see</h2><ul>" +
      limits +
      "</ul>" +
      "<p class=\"stamp\">MainImage Pass. Not affiliated with Amazon, Inc.</p>" +
      "</body></html>"
    );
  }

  function downloadReport() {
    if (!state.audit) return;
    var blob = new Blob([reportHtml()], { type: "text/html" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "suppression-rescue-audit-report.html";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  /* -------------------------------------------------------------- sample */
  function loadSample(url, filename, title, bullets, attrs) {
    setProgress("Loading the sample listing...");
    fetch(url)
      .then(function (r) {
        return r.blob();
      })
      .then(function (blob) {
        var file = new File([blob], filename, { type: "image/jpeg" });
        $("titleInput").value = title;
        $("bulletsInput").value = bullets;
        $("brandInput").value = attrs.brand;
        $("colorInput").value = attrs.color;
        $("sizeInput").value = attrs.size;
        loadPhotoFile(file);
        setProgress("Sample loaded. Press Run audit.");
        setTimeout(hideProgress, 2000);
      })
      .catch(function () {
        setProgress("The sample photo could not be loaded.");
      });
  }

  var BAD_TITLE =
    "Men's Running Shoes Running Sneakers for Men Running Athletes Lightweight Running Shoes";
  var GOOD_TITLE = "Velocity Men's Running Shoes, Lightweight Mesh, Navy";
  var GOOD_BULLETS =
    "Breathable mesh upper keeps feet cool\nLightweight sole for long runs\nDurable rubber outsole";
  var GOOD_ATTRS = { brand: "Velocity", color: "Navy / Amber", size: "US 9" };

  function loadBadSample() {
    loadSample(
      "/static/examples/sneakers-after-with-badge.jpg",
      "sneakers-after-with-badge.jpg",
      BAD_TITLE,
      GOOD_BULLETS,
      GOOD_ATTRS
    );
  }

  function loadCleanSample() {
    loadSample(
      "/static/examples/clean-sample.jpg",
      "clean-sample.jpg",
      GOOD_TITLE,
      GOOD_BULLETS,
      GOOD_ATTRS
    );
  }

  /* ---------------------------------------------------------------- init */
  function init() {
    var drop = $("drop");
    var input = $("photoInput");
    drop.addEventListener("click", function () {
      input.click();
    });
    input.addEventListener("change", function () {
      loadPhotoFile(input.files[0]);
    });
    ["dragover", "dragenter"].forEach(function (ev) {
      drop.addEventListener(ev, function (e) {
        e.preventDefault();
        drop.classList.add("over");
      });
    });
    ["dragleave", "drop"].forEach(function (ev) {
      drop.addEventListener(ev, function (e) {
        e.preventDefault();
        drop.classList.remove("over");
      });
    });
    drop.addEventListener("drop", function (e) {
      var f = e.dataTransfer.files && e.dataTransfer.files[0];
      loadPhotoFile(f);
    });
    $("runBtn").addEventListener("click", runAudit);
    $("sampleBtn").addEventListener("click", loadBadSample);
    $("cleanSampleBtn").addEventListener("click", loadCleanSample);
    $("downloadBtn").addEventListener("click", downloadReport);
    $("printBtn").addEventListener("click", function () {
      window.print();
    });
    $("stampLine").textContent =
      "Rules version " +
      AuditRules.version +
      " (snapshot " +
      AuditRules.snapshotDate +
      ")";
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
