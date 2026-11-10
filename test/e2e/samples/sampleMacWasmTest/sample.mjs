// Shared consumer-side case runner for sampleMacWasmTest.
//
// CLI-first: `runCases` returns a canonical `results` payload and a SEPARATE
// environment report. Exit 0 = all cases pass, 1 = functional failure,
// 2 = environment/setup failure (sdk-e2e-sample-app-matrix.md §5.3).
// Expected values are INDEPENDENT, human-reviewed golden literals — this file
// never recomputes core behaviour and never reimplements it in JS.

import {
  CASES,
  GOLDEN_RESULTS,
  NEGATIVE_CASES,
  NEGATIVE_GOLDEN_RESULTS,
} from './golden.mjs';

const PROPAGATION_HEADER_GOLDEN = 'X-Trace-Id';

export function environmentReport(core, extra = {}) {
  return {
    product: 'kylinlogger',
    language: 'js-lite',
    binding: 'wasm',
    native_loaded: Boolean(core && core.nativeLoaded),
    sdk_version: core ? core.version() : '',
    ...extra,
  };
}

// Byte-identical comparison against reviewed goldens (NOT against the core's
// own output), plus an explicit case-coverage check so a dropped case cannot
// turn an empty run into a green result.
function matchesGolden(results, golden, expectedCases) {
  return JSON.stringify(results) === JSON.stringify(golden)
    && JSON.stringify(results.map((r) => r.case_id)) === JSON.stringify([...expectedCases]);
}

/**
 * `load` is injected by the host (browser import map or the Node runner), so
 * this consumer app contains no repository paths and no private SDK sources.
 */
export async function runCases({ load, wasmUrl, negative = false, writeReport = () => {} }) {
  const results = [];

  if (negative) {
    // C08: a missing/unloadable native core MUST be a hard error. A silent
    // success or a pure-JS fallback is a functional failure.
    let hardError = false;
    try {
      await load({ wasmUrl: '/does-not-exist/kylinlogger.wasm' });
    } catch {
      hardError = true;
    }
    results.push({ case_id: 'C08', ok: hardError, error_code: hardError ? 0 : -1, value: '***' });
    writeReport({ results }, { negative_missing_lib: true, native_loaded: false });
    return {
      results,
      exitCode: matchesGolden(results, NEGATIVE_GOLDEN_RESULTS, NEGATIVE_CASES) ? 0 : 1,
    };
  }

  let core;
  try {
    core = await load({ wasmUrl });
  } catch (error) {
    writeReport({ results }, { error: String(error && error.message ? error.message : error) });
    return { results, exitCode: 2 };
  }
  if (!core.nativeLoaded) {
    writeReport({ results }, { error: 'native core not loaded' });
    return { results, exitCode: 2 };
  }

  // C01 — identity through the public API, compared against the fixed golden.
  const version = core.version();
  results.push({
    case_id: 'C01',
    ok: version === GOLDEN_RESULTS[0].value
      && core.propagationHeader() === PROPAGATION_HEADER_GOLDEN,
    error_code: 0,
    value: version,
  });

  // C05 — create -> use -> destroy lifecycle. A trap or a lost error code fails.
  let lifecycleOk = false;
  let handle = null;
  try {
    handle = core.create({ service: 'sampleMacWasmTest', level: 'info' });
    handle.flush();
    lifecycleOk = handle.queueDropped() === 0;
    handle.destroy();
    handle = null;
  } catch {
    lifecycleOk = false;
  } finally {
    if (handle) handle.destroy();
  }
  results.push({ case_id: 'C05', ok: lifecycleOk, error_code: lifecycleOk ? 0 : -3, value: '***' });

  writeReport({ results }, environmentReport(core));
  return { results, exitCode: matchesGolden(results, GOLDEN_RESULTS, CASES) ? 0 : 1 };
}
