//! # KylinLogger — core (single implementation)
//!
//! Per `kylin-sdk-architecture.md` §2 (SSoT), **all** KylinLogger business logic
//! lives here, once. Language wrappers (`wrappers/<lang>/`) are thin glue over
//! the stable C ABI exported from [`ffi`] and declared in `include/kylinlogger.h`.
//!
//! The log pipeline is:
//!
//! ```text
//! gate -> envelope -> async-queue -> redaction-sink -> destinations
//! ```
//!
//! Every failure on the log path is fail-closed: a safe placeholder (`***`) or a
//! drop — never raw sensitive data, never a crash. Sink redaction is **always**
//! delegated to KylinMask `logger-v1` (one-way dependency KylinLogger →
//! KylinMask; no local deny-list, no reverse import).
//!
//! Artifacts: `cdylib` (dynamic library) + `staticlib` (static library) + the C
//! header. Source is never published.

pub mod adapter;
pub mod async_queue;
pub mod destinations;
pub mod device_id;
pub mod envelope;
pub mod ffi;
pub mod level_gate;
pub mod path_resolver;
pub mod redaction_sink;
pub mod trace_context;

pub use adapter::{detect_container, init, InitOptions, Logger};
pub use async_queue::{AsyncQueue, QueueStats, DEFAULT_CAPACITY};
pub use envelope::{assemble, AssembleInput, Envelope};
