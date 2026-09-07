## 0.1.0

- Initial release of the Dart adapter: 9-module pipeline (adapter, envelope,
  level-gate, trace-context, device-id, async-queue, redaction-sink,
  destinations, path-resolver).
- 9-field JSON envelope (`timestamp`, `level`, `service`, `trace_id`,
  `span_id`, `device_id`, `logger`, `message`, `fields`).
- Bounded non-blocking async queue with drop-oldest overflow and `flush()`.
- Sink redaction delegated to KylinMask `logger-v1` (fail-closed, no raw
  passthrough).
- Daily-rotating file / console destinations with container and test-mode
  handling.
- 24 E2E conformance cases green against `test/fixtures/conformance.json`.
