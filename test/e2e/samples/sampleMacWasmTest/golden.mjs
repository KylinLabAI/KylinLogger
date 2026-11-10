// Human-reviewed, FIXED golden literals for the shared basic case set.
// These are NEVER generated from the core's own output and are never
// regenerated to make a failing run pass (sdk-e2e-sample-app-matrix.md §6).
// A C ABI major bump or a version bump requires a reviewed golden update.

export const CASES = Object.freeze(['C01', 'C05']);
export const NEGATIVE_CASES = Object.freeze(['C08']);

export const GOLDEN_RESULTS = Object.freeze([
  { case_id: 'C01', ok: true, error_code: 0, value: '0.1.0' },
  { case_id: 'C05', ok: true, error_code: 0, value: '***' },
]);

export const NEGATIVE_GOLDEN_RESULTS = Object.freeze([
  { case_id: 'C08', ok: true, error_code: 0, value: '***' },
]);
