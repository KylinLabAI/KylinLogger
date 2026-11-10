// Node host for sampleMacWasmTest (CI / offline CLI contract).
// The wrapper module comes from the INSTALLED published asset through
// KYLINLOGGER_JSLITE_MODULE — never from a repository-relative path.

import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

import { runCases } from './sample.mjs';

const modulePath = process.env.KYLINLOGGER_JSLITE_MODULE;
if (!modulePath) {
  console.error('environment failure: KYLINLOGGER_JSLITE_MODULE is not set '
    + '(declare + install the published jslite-any asset first)');
  process.exit(2);
}

const { loadCore } = await import(pathToFileURL(resolve(modulePath)).href);
// A file-backed transport for the local/Node host; the browser host uses fetch.
const fetchImpl = async (path) => ({
  ok: true,
  arrayBuffer: async () => readFileSync(path),
});
const load = (options) => loadCore({ ...options, fetchImpl });

const resultsOut = process.env.KYLINLOGGER_E2E_OUT || '';
const envOut = process.env.KYLINLOGGER_E2E_ENV_OUT || '';
const writeReport = (payload, environment) => {
  if (resultsOut) {
    mkdirSync(dirname(resultsOut), { recursive: true });
    writeFileSync(resultsOut, JSON.stringify(payload) + '\n');
  }
  if (envOut) {
    mkdirSync(dirname(envOut), { recursive: true });
    writeFileSync(envOut, JSON.stringify(environment, null, 2) + '\n');
  }
  console.log(JSON.stringify({ results: payload.results, environment }));
};

const { exitCode } = await runCases({
  load,
  wasmUrl: process.env.KYLINLOGGER_WASM || '',
  negative: process.env.KYLIN_E2E_NEGATIVE === '1',
  writeReport,
});
process.exit(exitCode);
