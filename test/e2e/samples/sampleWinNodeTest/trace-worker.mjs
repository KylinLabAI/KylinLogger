// One worker thread of the XL-TRC-03 cross-thread isolation case.
//
// Node cannot pass a native handle across workers, so each worker owns a logger
// writing to its own directory. Both worker threads live in the same process and
// load the same core library, so a non-thread-local trace carrier would leak the
// other thread's trace_id into this worker's lines.
import { workerData } from 'node:worker_threads';
import { init } from '../../../../wrappers/ts/src/index.mjs';

const { dir, traceId, component, barrier } = workerData;
const state = new Int32Array(barrier);

// Two-party reusable barrier over a SharedArrayBuffer: both workers leave a
// phase only after both arrive.
function gate(index) {
  const arrived = Atomics.add(state, index, 1) + 1;
  Atomics.notify(state, index);
  if (arrived === 2) return;
  let seen = Atomics.load(state, index);
  while (seen < 2) {
    Atomics.wait(state, index, seen, 100);
    seen = Atomics.load(state, index);
  }
}

const logger = init({ service: 'conformance-svc', level: 'info', dest: 'file', logDir: dir });
logger.withTrace(traceId, null, () => {
  gate(0);                                  // both workers are inside a trace
  logger.info(component, 'inside');
  gate(1);                                  // both logged before either pops
});
logger.info(component, 'outside');
logger.flush();
logger.close();
