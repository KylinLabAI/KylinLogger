// destinations — routes masked envelopes to rotating file / console sinks
// (ACR-6/7, tech_design §2.4/§5.3). Auto-fallback to console when a
// destination is unavailable; test-mode redirects via path-resolver (temp).
// Thread-safe: Write may be called from the async-queue drain worker.

package kylinlogger

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync/atomic"
	"time"
)

// RotationConfig controls file rotation.
type RotationConfig struct {
	SizeBytes int64
	Daily     bool
	Keep      int
}

// DefaultRotation matches the conformance fixture `rotation`.
var DefaultRotation = RotationConfig{
	SizeBytes: 10 * 1024 * 1024,
	Daily:     true,
	Keep:      20,
}

// DestConfig mirrors the Rust DestConfig (and TS DestConfig).
type DestConfig struct {
	// Dest: 'file' | 'console' | 'file,console' | 'oslog' | 'logcat'.
	Dest          string
	Service       string
	LogDir        string
	TestMode      bool
	ContainerMode bool
	Rotation      RotationConfig
}

// Destinations fans out masked envelopes to the configured sinks.
type Destinations struct {
	service      string
	logDirPath   string
	rotation     RotationConfig
	dests        []string
	fileFallback atomic.Bool
}

// NewDestinations resolves the sink list once. Container mode forces
// stdout/console (contract §11); test-mode redirect wins over any explicit
// logDir: file sinks go to the run-scoped temp dir, never a real log dir
// (ACR-6/SC5).
func NewDestinations(cfg DestConfig) *Destinations {
	logDirPath := cfg.LogDir
	if cfg.TestMode || logDirPath == "" {
		logDirPath = LogDir(cfg.Service)
	}
	var dests []string
	if cfg.ContainerMode {
		dests = []string{"console"}
	} else {
		for _, part := range strings.Split(cfg.Dest, ",") {
			if part = strings.TrimSpace(part); part != "" {
				dests = append(dests, part)
			}
		}
		if len(dests) == 0 {
			dests = []string{"file"}
		}
	}
	rotation := cfg.Rotation
	if rotation == (RotationConfig{}) {
		rotation = DefaultRotation
	}
	return &Destinations{
		service:    cfg.Service,
		logDirPath: logDirPath,
		rotation:   rotation,
		dests:      dests,
	}
}

// Write fans out one masked envelope to every configured sink.
func (d *Destinations) Write(masked Envelope) {
	line := ToLine(&masked)
	for _, dest := range d.dests {
		if dest == "file" {
			d.writeFile(line)
		} else {
			// console / oslog / logcat echo — stdout/JSON (ACR-6/7).
			fmt.Println(line)
		}
	}
}

func (d *Destinations) writeFile(line string) {
	if d.fileFallback.Load() {
		fmt.Println(line) // ACR-7 fallback; never silently lost
		return
	}
	if err := d.tryWriteFile(line); err != nil {
		d.fileFallback.Store(true)
		fmt.Println(line) // dest unavailable -> console fallback (ACR-7)
	}
}

func (d *Destinations) tryWriteFile(line string) error {
	EnsureDir(d.logDirPath)
	today := IsoDate(time.Now())
	base := d.service + "-" + today + ".log"
	filePath := filepath.Join(d.logDirPath, base)
	f, err := os.OpenFile(filePath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	if _, err := f.WriteString(line + "\n"); err != nil {
		f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	d.rotateIfNeeded(filePath, base)
	return nil
}

// rotateIfNeeded performs size rotation (10 MB split) + daily keep (<= 20
// files). Best-effort — rotation never breaks the log path.
func (d *Destinations) rotateIfNeeded(filePath, base string) {
	if st, err := os.Stat(filePath); err == nil && st.Size() >= d.rotation.SizeBytes {
		for n := d.rotation.Keep - 1; n >= 1; n-- {
			from, to := numbered(filePath, n), numbered(filePath, n+1)
			if _, err := os.Stat(from); err == nil {
				_ = os.Rename(from, to)
			}
		}
		_ = os.Rename(filePath, numbered(filePath, 1))
	}
	if !d.rotation.Daily {
		return
	}
	entries, err := os.ReadDir(d.logDirPath)
	if err != nil {
		return
	}
	type fileAge struct {
		path string
		m    time.Time
	}
	var list []fileAge
	for _, e := range entries {
		name := e.Name()
		if !isRotatingLog(name, d.service) {
			continue
		}
		if info, err := e.Info(); err == nil {
			list = append(list, fileAge{filepath.Join(d.logDirPath, name), info.ModTime()})
		}
	}
	sort.Slice(list, func(i, j int) bool { return list[i].m.After(list[j].m) }) // newest first
	for i := d.rotation.Keep; i < len(list); i++ {
		_ = os.Remove(list[i].path)
	}
}

func numbered(filePath string, n int) string {
	return fmt.Sprintf("%s.%d", filePath, n)
}

// isRotatingLog reports whether name matches `<service>-YYYY-MM-DD.log[.N]`
// rotating-log names only (never config records such as device_id.json).
func isRotatingLog(name, service string) bool {
	prefix := service + "-"
	if !strings.HasPrefix(name, prefix) {
		return false
	}
	rest := name[len(prefix):]
	if len(rest) < 10 {
		return false
	}
	date := rest[:10]
	if date[4] != '-' || date[7] != '-' {
		return false
	}
	if !allDigits(date[:4]) || !allDigits(date[5:7]) || !allDigits(date[8:10]) {
		return false
	}
	tail := rest[10:]
	if tail == ".log" || tail == ".log." {
		return true
	}
	return strings.HasPrefix(tail, ".log.") && allDigits(tail[5:])
}

func allDigits(s string) bool {
	if s == "" {
		return false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}