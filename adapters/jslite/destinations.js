// destinations - routes masked envelopes to rotating file / console sinks
// (ACR-6/7, tech_design 2.4/5.3). Auto-fallback to console when a destination
// is unavailable; test-mode redirects via path-resolver (temp dir).
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { isoDate, toLine } = require('./envelope.js');
const { logDir, ensureDir } = require('./path-resolver.js');

const DEFAULT_ROTATION = { sizeBytes: 10 * 1024 * 1024, daily: true, keep: 20 };

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

class Destinations {
  constructor(cfg) {
    this.service = cfg.service;
    this.testMode = !!cfg.testMode;
    this.containerMode = !!cfg.containerMode;
    this.rotation = cfg.rotation ?? DEFAULT_ROTATION;
    // Test-mode redirect wins over any explicit logDir: file sinks go
    // to the run-scoped temp dir, never a real log dir (ACR-6/SC5).
    this.logDirPath = this.testMode ? logDir(cfg.service) : cfg.logDir ?? logDir(cfg.service);
    this.fileFallbackToConsole = false;
    this.configure(cfg.dest);
  }

  // Resolve dest list; container mode forces stdout/console (contract 11).
  configure(dest) {
    if (this.containerMode) {
      this.dests = ['console'];
      return;
    }
    const parts = String(dest || '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    this.dests = parts.length > 0 ? parts : ['file'];
  }

  // Fan-out one masked envelope to every configured sink.
  write(masked) {
    const line = toLine(masked);
    for (const d of this.dests) {
      if (d === 'file') {
        this.writeFile(line);
      } else {
        // console / oslog / logcat echo - stdout/JSON in non-fs environments
        console.log(line);
      }
    }
  }

  writeFile(line) {
    if (this.fileFallbackToConsole) {
      console.log(line); // ACR-7 fallback; never silently lost
      return;
    }
    try {
      ensureDir(this.logDirPath);
      const today = isoDate(new Date());
      const baseName = this.service + '-' + today + '.log';
      const filePath = path.join(this.logDirPath, baseName);
      fs.appendFileSync(filePath, line + '\n');
      this.rotateIfNeeded(filePath);
    } catch {
      this.fileFallbackToConsole = true;
      console.log(line); // dest unavailable -> console fallback (ACR-7)
    }
  }

  // Size rotation (10 MB split) + daily keep (<= 20 files). Best-effort -
  // rotation never breaks the log path.
  rotateIfNeeded(filePath) {
    try {
      const st = fs.statSync(filePath);
      if (st.size >= this.rotation.sizeBytes) {
        for (let n = this.rotation.keep - 1; n >= 1; n--) {
          const from = filePath + '.' + n;
          const to = filePath + '.' + (n + 1);
          if (fs.existsSync(from)) fs.renameSync(from, to);
        }
        fs.renameSync(filePath, filePath + '.1');
      }
      if (this.rotation.daily) {
        const re = new RegExp(
          '^' + escapeRegExp(this.service) + '-\\d{4}-\\d{2}-\\d{2}\\.log(\\.[0-9]+)?$'
        );
        const files = fs
          .readdirSync(this.logDirPath)
          .filter((f) => re.test(f))
          .map((f) => {
            const p = path.join(this.logDirPath, f);
            let t = 0;
            try {
              t = fs.statSync(p).mtimeMs;
            } catch {
              t = 0;
            }
            return { f, p, t };
          })
          .sort((a, b) => b.t - a.t);
        for (const extra of files.slice(this.rotation.keep)) {
          try {
            fs.rmSync(extra.p, { force: true });
          } catch {
            /* best-effort */
          }
        }
      }
    } catch {
      /* rotation is best-effort; never breaks the log path */
    }
  }
}

module.exports = { Destinations, DEFAULT_ROTATION };