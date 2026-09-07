//! # KylinLogger — brand-agnostic logging SDK (Rust adapter)
//!
//! A portable logging SDK implemented as thin per-language adapters. This
//! crate is the **Rust** adapter. The log pipeline is:
//!
//! ```text
//! gate -> envelope -> async-queue -> redaction-sink -> destinations
//! ```
//!
//! (tech_design §4.1). Every failure on the log path is fail-closed: a safe
//! placeholder (`***`) or a drop — never raw sensitive data, never a crash.
//! Sink redaction is **always** delegated to KylinMask `logger-v1` (one-way
//! dependency KylinLogger → KylinMask; no local deny-list, no reverse import).
//!
//! # Example
//!
//! ```no_run
//! use kylinlogger::{init, InitOptions};
//!
//! let logger = init(InitOptions {
//!     service: "my-app".to_string(),
//!     ..Default::default()
//! });
//! logger.info("comp", "user updated", None);
//! logger.flush();
//! ```

pub mod adapter;
pub mod async_queue;
pub mod destinations;
pub mod device_id;
pub mod envelope;
pub mod level_gate;
pub mod path_resolver;
pub mod redaction_sink;
pub mod trace_context;

pub use adapter::{detect_container, init, InitOptions, Logger};
pub use async_queue::{AsyncQueue, QueueStats, DEFAULT_CAPACITY};
pub use envelope::{assemble, AssembleInput, Envelope};
