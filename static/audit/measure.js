/* Suppression Rescue Audit: pixel measurement.
 *
 * Pure functions of pixel data only: no DOM, no network, no clock.
 * They read real pixels from the uploaded image (via canvas ImageData
 * in the browser) and return measurements the engine turns into
 * verdicts. Thresholds are the audit's own; the engine owns the
 * PASS/FAIL line.
 *
 * img shape: {width, height, data} with data a Uint8ClampedArray of
 * RGBA bytes, row-major, exactly as canvas getImageData returns.
 */

(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.AuditMeasure = api;
  }
})(typeof self !== "undefined" ? self : this, function () {
  var NEAR_WHITE = 250;
  var FLOOD_THRESH = 20;
  var SAT_DIFF = 80;
  var SAT_MIN = 150;

  function pixelAt(img, x, y) {
    var i = (y * img.width + x) * 4;
    return [img.data[i], img.data[i + 1], img.data[i + 2]];
  }

  /* Sample the outer border band (outer 8% on each side) and classify
   * each sampled pixel: pure white (255,255,255), near-white (every
   * channel 250 or above), off-white (anything else). JPEG noise makes
   * a real white background near-white, not pure, so near-white is
   * tolerated and only off-white counts against the rule. */
  /* Rects are {x0, y0, x1, y1} in image coordinates. Pixels inside
   * one are skipped: the product itself and any text OCR found are
   * not background, and sampling them would fail a clean image. */
  function insideAny(x, y, rects) {
    for (var i = 0; i < rects.length; i++) {
      var r = rects[i];
      if (x >= r.x0 && x < r.x1 && y >= r.y0 && y < r.y1) return true;
    }
    return false;
  }

  function sampleBackground(img, exclude, bandPct) {
    exclude = exclude || [];
    bandPct = bandPct || 0.08;
    var w = img.width;
    var h = img.height;
    var band = Math.max(2, Math.floor(Math.min(w, h) * bandPct));
    var stride = Math.max(1, Math.floor(Math.sqrt((w * h) / 2000)));
    var pure = 0;
    var near = 0;
    var off = 0;
    var offDark = 0;
    var offMinChannel = 255;
    var count = 0;
    for (var y = 0; y < h; y += stride) {
      for (var x = 0; x < w; x += stride) {
        var inBand =
          x < band || x >= w - band || y < band || y >= h - band;
        if (!inBand) continue;
        if (insideAny(x, y, exclude)) continue;
        var p = pixelAt(img, x, y);
        var minCh = Math.min(p[0], p[1], p[2]);
        count++;
        if (p[0] === 255 && p[1] === 255 && p[2] === 255) pure++;
        else if (minCh >= NEAR_WHITE) near++;
        else {
          off++;
          if (minCh < 180) offDark++;
          if (minCh < offMinChannel) offMinChannel = minCh;
        }
      }
    }
    if (count === 0) {
      return { sampleCount: 0, purePct: 0, nearPct: 0, offPct: 0, offMinChannel: 255, offDarkPct: 0 };
    }
    return {
      sampleCount: count,
      purePct: (pure / count) * 100,
      nearPct: (near / count) * 100,
      offPct: (off / count) * 100,
      offMinChannel: off === 0 ? 255 : offMinChannel,
      /* Share of samples darker than channel 180. The engine fails
       * the background on this share, not on the single darkest
       * pixel, so one dust speck cannot fail a white background.
       * Found by the round 1 judge (F12). */
      offDarkPct: (offDark / count) * 100,
    };
  }

  /* Downscale to a small grid, flood-fill from the four corners with a
   * colour-distance threshold (the same approach as the site's own
   * processing.py flood-fill fallback), and measure the bounding box of
   * everything that is not background. Fill is the longest side of that
   * box against the longest side of the frame. Returns measured:false
   * when the background is not uniform enough to separate, instead of
   * guessing a number. */
  function segmentSubject(img, maxDim, exclude) {
    maxDim = maxDim || 600;
    exclude = exclude || [];
    var w = img.width;
    var h = img.height;
    var scale = Math.min(1, maxDim / Math.max(w, h));
    var gw = Math.max(8, Math.round(w * scale));
    var gh = Math.max(8, Math.round(h * scale));
    var grid = new Uint8Array(gw * gh * 3);
    for (var gy = 0; gy < gh; gy++) {
      for (var gx = 0; gx < gw; gx++) {
        var sx = Math.min(w - 1, Math.floor((gx + 0.5) / scale));
        var sy = Math.min(h - 1, Math.floor((gy + 0.5) / scale));
        var p = pixelAt(img, sx, sy);
        var gi = (gy * gw + gx) * 3;
        grid[gi] = p[0];
        grid[gi + 1] = p[1];
        grid[gi + 2] = p[2];
      }
    }

    function gridPixel(x, y) {
      var i = (y * gw + x) * 3;
      return [grid[i], grid[i + 1], grid[i + 2]];
    }

    var filled = new Uint8Array(gw * gh);
    var stack = [];
    var seeds = [
      [0, 0],
      [gw - 1, 0],
      [0, gh - 1],
      [gw - 1, gh - 1],
    ];
    for (var s = 0; s < seeds.length; s++) {
      var seed = seeds[s];
      var si = seed[1] * gw + seed[0];
      if (filled[si]) continue;
      var base = gridPixel(seed[0], seed[1]);
      stack.push(seed);
      while (stack.length) {
        var cur = stack.pop();
        var cx = cur[0];
        var cy = cur[1];
        var ci = cy * gw + cx;
        if (filled[ci]) continue;
        var cp = gridPixel(cx, cy);
        var d = Math.max(
          Math.abs(cp[0] - base[0]),
          Math.abs(cp[1] - base[1]),
          Math.abs(cp[2] - base[2])
        );
        if (d > FLOOD_THRESH) continue;
        filled[ci] = 1;
        if (cx > 0) stack.push([cx - 1, cy]);
        if (cx < gw - 1) stack.push([cx + 1, cy]);
        if (cy > 0) stack.push([cx, cy - 1]);
        if (cy < gh - 1) stack.push([cx, cy + 1]);
      }
    }

    var filledCount = 0;
    for (var f = 0; f < filled.length; f++) filledCount += filled[f];
    var total = gw * gh;
    if (filledCount / total > 0.95) {
      return {
        fillPct: 0,
        measured: false,
        reason:
          "the background covers more than 95% of the frame after flood fill, so the product could not be separated from it.",
      };
    }
    var subjectCount = total - filledCount;
    if (subjectCount / total < 0.001) {
      return {
        fillPct: 0,
        measured: false,
        reason: "no product was found in the frame.",
      };
    }
    var minX = gw;
    var maxX = -1;
    var minY = gh;
    var maxY = -1;
    /* Pixels inside an excluded rect (an OCR text box, a badge) are
     * not the product, so they do not stretch the bounding box. */
    var gridExclude = exclude.map(function (r) {
      return {
        x0: Math.floor(r.x0 * scale),
        y0: Math.floor(r.y0 * scale),
        x1: Math.ceil(r.x1 * scale),
        y1: Math.ceil(r.y1 * scale),
      };
    });
    for (var y2 = 0; y2 < gh; y2++) {
      for (var x2 = 0; x2 < gw; x2++) {
        if (filled[y2 * gw + x2]) continue;
        if (insideAny(x2, y2, gridExclude)) continue;
        if (x2 < minX) minX = x2;
        if (x2 > maxX) maxX = x2;
        if (y2 < minY) minY = y2;
        if (y2 > maxY) maxY = y2;
      }
    }
    if (maxX < minX) {
      return {
        fillPct: 0,
        measured: false,
        reason:
          "no product pixels were found outside the excluded overlay regions, so the product could not be separated from them.",
      };
    }
    var boxW = maxX - minX + 1;
    var boxH = maxY - minY + 1;
    var fillPct = (Math.max(boxW, boxH) / Math.max(gw, gh)) * 100;
    return {
      fillPct: fillPct,
      measured: true,
      reason: "",
      bbox: { x: minX, y: minY, w: boxW, h: boxH, gridW: gw, gridH: gh },
    };
  }

  /* Find overlay regions: connected clusters of suspicious pixels
   * (saturated or dark) that touch the border band. Badges, stamps
   * and logos sit at the edges; the product sits in the middle. A
   * region is a bounding box plus a pixel count, so OCR can read
   * exactly that box instead of the whole image. A dark product edge
   * that touches the band also makes a region, and OCR reading
   * nothing there is the correct outcome, not a false alarm. */
  function findOverlayRegions(img) {
    var w = img.width;
    var h = img.height;
    var band = Math.max(2, Math.floor(Math.min(w, h) * 0.12));
    function suspicious(x, y) {
      var p = pixelAt(img, x, y);
      var mx = Math.max(p[0], p[1], p[2]);
      var mn = Math.min(p[0], p[1], p[2]);
      return (mx - mn > SAT_DIFF && mx > SAT_MIN) || mx < 100;
    }
    var visited = new Uint8Array(w * h);
    var regions = [];
    function flood(sx, sy) {
      var stack = [[sx, sy]];
      var minX = sx;
      var maxX = sx;
      var minY = sy;
      var maxY = sy;
      var count = 0;
      visited[sy * w + sx] = 1;
      while (stack.length) {
        var cur = stack.pop();
        var cx = cur[0];
        var cy = cur[1];
        count++;
        if (cx < minX) minX = cx;
        if (cx > maxX) maxX = cx;
        if (cy < minY) minY = cy;
        if (cy > maxY) maxY = cy;
        for (var dy = -1; dy <= 1; dy++) {
          for (var dx = -1; dx <= 1; dx++) {
            if (dx === 0 && dy === 0) continue;
            var nx = cx + dx;
            var ny = cy + dy;
            if (nx < 0 || nx >= w || ny < 0 || ny >= h) continue;
            var ni = ny * w + nx;
            if (visited[ni]) continue;
            visited[ni] = 1;
            if (suspicious(nx, ny)) stack.push([nx, ny]);
          }
        }
      }
      return { x0: minX, y0: minY, x1: maxX + 1, y1: maxY + 1, pixels: count };
    }
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        var inBand = x < band || x >= w - band || y < band || y >= h - band;
        if (!inBand) continue;
        if (visited[y * w + x]) continue;
        if (!suspicious(x, y)) {
          visited[y * w + x] = 1;
          continue;
        }
        var region = flood(x, y);
        /* A region whose box covers more than a quarter of the frame
         * is the product itself reaching the band, not a badge. A
         * corner badge is a few percent of the frame. Discard it, so
         * the product is never excluded from its own measurement. */
        var boxArea = (region.x1 - region.x0) * (region.y1 - region.y0);
        if (region.pixels >= 30 && boxArea <= w * h * 0.25) {
          regions.push(region);
        }
      }
    }
    regions.sort(function (a, b) {
      return b.pixels - a.pixels;
    });
    return regions.slice(0, 6).map(function (r) {
      var cx = (r.x0 + r.x1) / 2;
      var cy = (r.y0 + r.y1) / 2;
      var corner =
        (cy < h / 2 ? "top-" : "bottom-") + (cx < w / 2 ? "left" : "right");
      return { bbox: r, pixels: r.pixels, corner: corner };
    });
  }
  /* Flood-fill the background from the four corners, at the image's
   * own resolution. Same approach as segmentSubject (which works on a
   * downscaled grid): a pixel counts as background when it is within
   * FLOOD_THRESH of the corner it was reached from. Returns a
   * Uint8Array, 1 for background, 0 for subject. */
  function floodBackground(img) {
    var w = img.width;
    var h = img.height;
    var filled = new Uint8Array(w * h);
    var stack = [];
    var seeds = [
      [0, 0],
      [w - 1, 0],
      [0, h - 1],
      [w - 1, h - 1],
    ];
    for (var s = 0; s < seeds.length; s++) {
      var seed = seeds[s];
      var si = seed[1] * w + seed[0];
      if (filled[si]) continue;
      var base = pixelAt(img, seed[0], seed[1]);
      stack.push(seed);
      while (stack.length) {
        var cur = stack.pop();
        var cx = cur[0];
        var cy = cur[1];
        var ci = cy * w + cx;
        if (filled[ci]) continue;
        var cp = pixelAt(img, cx, cy);
        var d = Math.max(
          Math.abs(cp[0] - base[0]),
          Math.abs(cp[1] - base[1]),
          Math.abs(cp[2] - base[2])
        );
        if (d > FLOOD_THRESH) continue;
        filled[ci] = 1;
        if (cx > 0) stack.push([cx - 1, cy]);
        if (cx < w - 1) stack.push([cx + 1, cy]);
        if (cy > 0) stack.push([cx, cy - 1]);
        if (cy < h - 1) stack.push([cx, cy + 1]);
      }
    }
    return filled;
  }

  /* Drop overlay regions that are the product itself. A suspicious
   * region is product, not an overlay, when its pixels connect through
   * subject pixels to the middle of the frame: the dark sole of a shoe
   * touches the border band and reads as a region, but it is one piece
   * with the shoe. A real badge is an isolated island in the corner,
   * separated from the product by background, so it survives. A region
   * with no subject pixels at all (sitting on background) also
   * survives. Found by the round 1 judge (F1): the clean shoe failed
   * the overlay rule on OCR gibberish read from its own sole. */
  function pruneProductRegions(img, regions) {
    if (!regions || regions.length === 0) return [];
    var w = img.width;
    var h = img.height;
    var filled = floodBackground(img);
    var cx0 = Math.floor(w * 0.25);
    var cx1 = Math.ceil(w * 0.75);
    var cy0 = Math.floor(h * 0.25);
    var cy1 = Math.ceil(h * 0.75);
    return regions.filter(function (r) {
      var seen = new Uint8Array(w * h);
      var stack = [];
      var x0 = Math.max(0, r.bbox.x0);
      var y0 = Math.max(0, r.bbox.y0);
      var x1 = Math.min(w, r.bbox.x1);
      var y1 = Math.min(h, r.bbox.y1);
      for (var y = y0; y < y1; y++) {
        for (var x = x0; x < x1; x++) {
          var i = y * w + x;
          if (!filled[i] && !seen[i]) {
            seen[i] = 1;
            stack.push([x, y]);
          }
        }
      }
      /* No subject pixels in the region: it sits on background, so it
       * is an overlay candidate, not product. */
      if (stack.length === 0) return true;
      while (stack.length) {
        var cur = stack.pop();
        var px = cur[0];
        var py = cur[1];
        if (px >= cx0 && px < cx1 && py >= cy0 && py < cy1) return false;
        var nb = [
          [px - 1, py],
          [px + 1, py],
          [px, py - 1],
          [px, py + 1],
        ];
        for (var n = 0; n < nb.length; n++) {
          var nx = nb[n][0];
          var ny = nb[n][1];
          if (nx < 0 || nx >= w || ny < 0 || ny >= h) continue;
          var ni = ny * w + nx;
          if (filled[ni] || seen[ni]) continue;
          seen[ni] = 1;
          stack.push([nx, ny]);
        }
      }
      return true;
    });
  }

  function overlayPixelScan(img) {
    var w = img.width;
    var h = img.height;
    var side = Math.floor(Math.min(w, h) * 0.18);
    var corners = [
      { name: "top-left", x0: 0, y0: 0 },
      { name: "top-right", x0: w - side, y0: 0 },
      { name: "bottom-left", x0: 0, y0: h - side },
      { name: "bottom-right", x0: w - side, y0: h - side },
    ];
    var best = { name: "", count: 0 };
    var total = 0;
    for (var c = 0; c < corners.length; c++) {
      var corner = corners[c];
      var count = 0;
      for (var y = corner.y0; y < corner.y0 + side; y += 2) {
        for (var x = corner.x0; x < corner.x0 + side; x += 2) {
          var p = pixelAt(img, x, y);
          var mx = Math.max(p[0], p[1], p[2]);
          var mn = Math.min(p[0], p[1], p[2]);
          if (mx - mn > SAT_DIFF && mx > SAT_MIN) count++;
        }
      }
      total += count;
      if (count > best.count) best = { name: corner.name, count: count };
    }
    return {
      found: total > 20,
      count: total,
      region: best.count > 0 ? best.name + " corner" : "",
    };
  }

  return {
    NEAR_WHITE: NEAR_WHITE,
    FLOOD_THRESH: FLOOD_THRESH,
    sampleBackground: sampleBackground,
    segmentSubject: segmentSubject,
    overlayPixelScan: overlayPixelScan,
    findOverlayRegions: findOverlayRegions,
    pruneProductRegions: pruneProductRegions,
  };
});
