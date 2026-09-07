// kylinlogger-jslite - CommonJS public API (no build step; zero runtime deps).
// Mirrors the Rust adapter's module set and the TS adapter's export naming.
'use strict';

const adapter = require('./adapter.js');
const envelope = require('./envelope.js');
const levelGate = require('./level-gate.js');
const traceContext = require('./trace-context.js');
const deviceId = require('./device-id.js');
const { AsyncQueue, DEFAULT_CAPACITY } = require('./async-queue.js');
const redaction = require('./redaction-sink.js');
const { Destinations, DEFAULT_ROTATION } = require('./destinations.js');
const pathResolver = require('./path-resolver.js');

module.exports = {
  init: adapter.init,
  detectContainer: adapter.detectContainer,
  envelope,
  levelGate,
  traceContext,
  deviceId,
  AsyncQueue,
  DEFAULT_CAPACITY,
  redaction,
  Destinations,
  DEFAULT_ROTATION,
  pathResolver,
};
module.exports.default = module.exports;