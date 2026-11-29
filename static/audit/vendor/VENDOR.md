# Vendored OCR files

Tesseract.js runs in the browser so the seller's image never leaves
their machine. The files are vendored here instead of loaded from a
CDN, so the audit page works with no third-party request and no
version drift.

- `tesseract.min.js` 6.0.1, `worker.min.js` 6.0.1
  Source: https://www.npmjs.com/package/tesseract.js (Apache License 2.0)
- `tesseract-core-simd-lstm.wasm.js`, `tesseract-core-simd-lstm.wasm`,
  `tesseract-core-lstm.wasm.js`, `tesseract-core-lstm.wasm` 6.1.2
  Source: https://www.npmjs.com/package/tesseract.js-core (Apache License 2.0)
  The LSTM engine is what Tesseract.js 6 loads by default. The SIMD
  pair loads on modern browsers; the plain pair is the fallback for
  browsers without WebAssembly SIMD.
- `tesseract-core-simd.wasm.js`, `tesseract-core-simd.wasm` 6.1.2
  Same source. The legacy engine pair, kept so the page still works
  if the LSTM engine is ever switched off.
- `eng.traineddata` (tessdata_fast, 4.0.0-compatible)
  Source: https://github.com/tesseract-ocr/tessdata_fast (Apache License 2.0)

The page passes these paths explicitly to `Tesseract.recognize`:
workerPath, corePath and langPath all point at `/static/audit/vendor`.
If any file fails to load, the overlay check reports UNMEASURED with
the reason and falls back to the saturated-pixel scan, marked as
limited.
