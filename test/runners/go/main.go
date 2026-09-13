// Go conformance suite — every E2E-* case from ta_plan.md, run against the
// BUILT adapter with the real KylinMask engine (SC8). Mirrors
// test/runners/rust/src/main.rs and reads the SAME shared fixtures
// (test/fixtures/conformance.json).
//
// Run: go run ./test/runners/go

package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"runtime"
	"sort"
	"strings"
	"time"

	"ai.kylinlab/kylinlogger"
)

const service = "conformance-svc"

// defaultKMDir: the gitignored vendor cache (<repoRoot>/vendor/kylinmask),
// resolved relative to this file. Env KYLINMASK_DIR (exported by
// tools/build.py) always wins; this only covers direct `go run` invocations.
var defaultKMDir = func() string {
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "..", "vendor", "kylinmask")
}()

var envelopeFields = []string{
	"timestamp", "level", "service", "trace_id", "span_id",
	"device_id", "logger", "message", "fields",
}

// ---------------------------------------------------------------------------
// Fixtures + tiny helpers
// ---------------------------------------------------------------------------

func fixturesPath() string {
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "fixtures", "conformance.json")
}

func loadFixtures() map[string]any {
	data, err := os.ReadFile(fixturesPath())
	if err != nil {
		panic(fmt.Sprintf("read conformance fixtures: %v", err))
	}
	var doc map[string]any
	if err := json.Unmarshal(data, &doc); err != nil {
		panic(fmt.Sprintf("parse conformance fixtures: %v", err))
	}
	return doc
}

func obj(v any) map[string]any {
	if m, ok := v.(map[string]any); ok {
		return m
	}
	return map[string]any{}
}

func arr(v any) []any {
	if a, ok := v.([]any); ok {
		return a
	}
	return nil
}

func str(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return ""
}

func caseOf(f map[string]any, group string, idx int) map[string]any {
	return obj(arr(obj(f["cases"])[group])[idx])
}

func matchesTimestamp(s string) bool {
	// ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$ (24 chars, UTC ms)
	b := []byte(s)
	if len(b) != 24 {
		return false
	}
	digits := func(start, end int) bool {
		for _, c := range b[start:end] {
			if c < '0' || c > '9' {
				return false
			}
		}
		return true
	}
	return digits(0, 4) && b[4] == '-' && digits(5, 7) && b[7] == '-' &&
		digits(8, 10) && b[10] == 'T' && digits(11, 13) && b[13] == ':' &&
		digits(14, 16) && b[16] == ':' && digits(17, 19) && b[19] == '.' &&
		digits(20, 23) && b[23] == 'Z'
}

func matchesDeviceID(s string) bool {
	if len(s) != 16 {
		return false
	}
	for _, c := range s {
		if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f' || c >= 'A' && c <= 'F') {
			return false
		}
	}
	return true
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

func isLogFile(name string) bool {
	if strings.HasSuffix(name, ".log") {
		return true
	}
	if i := strings.LastIndex(name, ".log."); i >= 0 {
		suffix := name[i+len(".log."):]
		if suffix == "" {
			return true
		}
		return allDigits(suffix)
	}
	return false
}

// readAllLines recursively reads every JSON envelope line from every rotating
// log file under dir (never config records such as device_id.json), oldest
// first.
func readAllLines(dir string) []map[string]any {
	var lines []map[string]any
	var walk func(d string)
	walk = func(d string) {
		entries, err := os.ReadDir(d)
		if err != nil {
			return
		}
		for _, e := range entries {
			p := filepath.Join(d, e.Name())
			if e.IsDir() {
				walk(p)
				continue
			}
			if !isLogFile(e.Name()) {
				continue
			}
			data, err := os.ReadFile(p)
			if err != nil {
				continue
			}
			for _, raw := range strings.Split(string(data), "\n") {
				t := strings.TrimSpace(raw)
				if t == "" {
					continue
				}
				var v map[string]any
				if json.Unmarshal([]byte(t), &v) == nil {
					lines = append(lines, v)
				}
			}
		}
	}
	walk(dir)
	sort.SliceStable(lines, func(i, j int) bool {
		return str(lines[i]["timestamp"]) < str(lines[j]["timestamp"])
	})
	return lines
}

func assertEnvelope(actual, expected map[string]any) error {
	for k, ev := range expected {
		av, ok := actual[k]
		if !ok {
			return fmt.Errorf("missing envelope field %s", k)
		}
		if k == "timestamp" && ev == "<TS>" {
			s, ok := av.(string)
			if !ok {
				return fmt.Errorf("timestamp not a string")
			}
			if !matchesTimestamp(s) {
				return fmt.Errorf("timestamp format: %s", s)
			}
			continue
		}
		if k == "device_id" && ev == "<DEVICE_ID>" {
			s, ok := av.(string)
			if !ok {
				return fmt.Errorf("device_id not a string")
			}
			if !matchesDeviceID(s) {
				return fmt.Errorf("device_id pattern: %s", s)
			}
			continue
		}
		if !reflect.DeepEqual(av, ev) {
			return fmt.Errorf("envelope field %s: got %v, want %v", k, av, ev)
		}
	}
	keys := make([]string, 0, len(actual))
	for k := range actual {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	want := append([]string(nil), envelopeFields...)
	sort.Strings(want)
	if len(keys) != len(want) {
		return fmt.Errorf("envelope has %d fields, want %d", len(keys), len(want))
	}
	for i := range keys {
		if keys[i] != want[i] {
			return fmt.Errorf("unexpected envelope key %s", keys[i])
		}
	}
	return nil
}

func noRaw(text string, values []string, label string) error {
	for _, v := range values {
		if strings.Contains(text, v) {
			return fmt.Errorf("%s: raw value leaked -> %s", label, v)
		}
	}
	return nil
}

func jsonOf(v any) string {
	b, err := json.Marshal(v)
	if err != nil {
		return ""
	}
	return string(b)
}

func eq(a, b any, what string) error {
	if reflect.DeepEqual(a, b) {
		return nil
	}
	return fmt.Errorf("%s: %v != %v", what, a, b)
}

func assertTrue(cond bool, what string) error {
	if cond {
		return nil
	}
	return fmt.Errorf("%s", what)
}
// ---------------------------------------------------------------------------
// Run workspace + env handling
// ---------------------------------------------------------------------------

var runCounter int

// workspace returns a fresh run-scoped workspace; sets KYLIN_CONFIG_DIR +
// KYLIN_TEST_MODE=0.
func workspace() string {
	n := runCounter
	runCounter++
	ms := time.Now().UnixMilli()
	runID := fmt.Sprintf("run-%d-%d-%d", ms, os.Getpid(), n)
	root := filepath.Join(os.TempDir(), "kylinlogger", runID)
	if err := os.MkdirAll(root, 0o755); err != nil {
		panic(fmt.Sprintf("create workspace: %v", err))
	}
	os.Setenv("KYLIN_CONFIG_DIR", filepath.Join(root, "config"))
	os.Setenv("KYLIN_TEST_MODE", "0")
	return root
}

type envPair struct {
	key string
	val *string
}

func some(s string) *string { return &s }

// withEnv sets/restores env vars around f (sequential runner; guards restore
// always). A nil val unsets the variable.
func withEnv(pairs []envPair, f func() error) error {
	saved := make(map[string]*string, len(pairs))
	for _, p := range pairs {
		if v, ok := os.LookupEnv(p.key); ok {
			vv := v
			saved[p.key] = &vv
		} else {
			saved[p.key] = nil
		}
	}
	for _, p := range pairs {
		if p.val != nil {
			os.Setenv(p.key, *p.val)
		} else {
			os.Unsetenv(p.key)
		}
	}
	r := f()
	for k, v := range saved {
		if v != nil {
			os.Setenv(k, *v)
		} else {
			os.Unsetenv(k)
		}
	}
	return r
}

func boolPtr(b bool) *bool { return &b }

// ---------------------------------------------------------------------------
// Child-mode entry points (cross-process checks: device stability, container
// stdout capture — the Go runner cannot redirect its own stdout in-process).
// ---------------------------------------------------------------------------

func childMain(mode string) {
	switch mode {
	case "device_probe":
		fmt.Println("DEVICE:" + kylinlogger.CurrentDeviceID())
	case "ctn_console":
		ws := os.Getenv("KYLIN_CTN_DIR")
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		logger.Info("app", "container line", nil)
		logger.Flush()
	case "ctn_fallback":
		ws := os.Getenv("KYLIN_CTN_DIR")
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		logger.Info("app", "fallback line", nil)
		logger.Flush()
	default:
		os.Exit(2)
	}
}

// childEnv builds the child env slice: parent env minus overridden keys, plus
// the new values (nil val = key removed).
func childEnv(extra map[string]*string) []string {
	var out []string
	for _, kv := range os.Environ() {
		k := kv
		if i := strings.IndexByte(kv, '='); i >= 0 {
			k = kv[:i]
		}
		if _, overridden := extra[k]; overridden {
			continue
		}
		out = append(out, kv)
	}
	for k, v := range extra {
		if v != nil {
			out = append(out, k+"="+*v)
		}
	}
	return out
}

func spawnChild(mode string, extra map[string]*string) (string, error) {
	exe, err := os.Executable()
	if err != nil {
		return "", fmt.Errorf("current_exe: %w", err)
	}
	cmd := exec.Command(exe)
	cmd.Env = append(childEnv(extra), "KYLIN_CONFORM_CHILD="+mode, "KYLIN_TEST_MODE=0")
	out, err := cmd.Output()
	if err != nil {
		return "", fmt.Errorf("spawn %s: %w", mode, err)
	}
	return string(out), nil
}

// stdoutEnvelopes parses every JSON envelope line from a child's stdout
// (container-mode sinks write console/JSON to stdout).
func stdoutEnvelopes(out string) []map[string]any {
	var envs []map[string]any
	for _, raw := range strings.Split(out, "\n") {
		t := strings.TrimSpace(raw)
		if t == "" {
			continue
		}
		var v map[string]any
		if json.Unmarshal([]byte(t), &v) == nil {
			envs = append(envs, v)
		}
	}
	return envs
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

func check(failures *[]string, name string, f func() error) {
	if err := f(); err != nil {
		fmt.Printf("  FAIL %s: %s\n", name, err)
		*failures = append(*failures, fmt.Sprintf("%s: %s", name, err))
		return
	}
	fmt.Printf("  PASS %s\n", name)
}
// ---------------------------------------------------------------------------
// The suite
// ---------------------------------------------------------------------------

func runSuite() int {
	f := loadFixtures()
	var failures []string

	// The whole suite runs against the real KylinMask engine (SC8).
	kmDir := os.Getenv("KYLINMASK_DIR")
	if kmDir == "" {
		kmDir = defaultKMDir
	}
	os.Setenv("KYLINMASK_DIR", kmDir)

	// ----------------------------------------------------------------- E1
	check(&failures, "E2E-ENV-1 [core]", func() error {
		c := caseOf(f, "envelope", 0)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		logger.Info(str(c["component"]), str(c["message"]), nil)
		logger.Flush()
		lines := readAllLines(ws)
		if err := eq(len(lines), 1, "one envelope line"); err != nil {
			return err
		}
		return assertEnvelope(lines[0], obj(c["expected"]))
	})

	check(&failures, "E2E-ENV-2 [full]", func() error {
		c := caseOf(f, "envelope", 1)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		fields := obj(c["fields"])
		logger.Warn(str(c["component"]), str(c["message"]), fields)
		logger.Flush()
		lines := readAllLines(ws)
		if err := eq(len(lines), 1, "one envelope line"); err != nil {
			return err
		}
		if err := assertEnvelope(lines[0], obj(c["expected"])); err != nil {
			return err
		}
		nested, _ := lines[0]["fields"].(map[string]any)["nested"].(map[string]any)
		if err := eq(nested, map[string]any{"region": "cn-east", "attempts": float64(3)}, "nested fields preserved"); err != nil {
			return err
		}
		return assertTrue(matchesTimestamp(str(lines[0]["timestamp"])), "timestamp pattern")
	})

	// ----------------------------------------------------------------- E2
	check(&failures, "E2E-LVL-1 [core]", func() error {
		c := caseOf(f, "level-gate", 0)
		ws := workspace()
		return withEnv([]envPair{{"KYLIN_LOG_LEVEL", some("info")}}, func() error {
			logger := kylinlogger.Init(kylinlogger.InitOptions{
				Service:  service,
				Dest:     "file",
				LogDir:   ws,
				TestMode: boolPtr(false),
			})
			for _, call := range arr(c["calls"]) {
				co := obj(call)
				logger.Log(str(co["level"]), str(co["component"]), str(co["message"]), nil)
			}
			logger.Flush()
			lines := readAllLines(ws)
			for _, call := range arr(c["calls"]) {
				co := obj(call)
				msg := str(co["message"])
				present := false
				for _, l := range lines {
					if str(l["message"]) == msg {
						present = true
						break
					}
				}
				emitted := co["emitted"].(bool)
				if err := eq(present, emitted, fmt.Sprintf("%s emitted=%v", msg, emitted)); err != nil {
					return err
				}
			}
			return nil
		})
	})

	check(&failures, "E2E-LVL-2 [full]", func() error {
		c := caseOf(f, "level-gate", 1)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
			Level:    "warn",
		})
		calls := arr(c["calls"])
		c0 := obj(calls[0])
		logger.Debug(str(c0["component"]), str(c0["message"]), nil)
		logger.Flush()
		if err := eq(len(readAllLines(ws)), 0, "debug dropped under warn gate"); err != nil {
			return err
		}
		logger.SetLevel("debug")
		logger.Debug(str(c0["component"]), str(c0["message"]), nil)
		c1 := obj(calls[1])
		logger.Trace(str(c1["component"]), str(c1["message"]), nil)
		logger.Flush()
		lines := readAllLines(ws)
		m0, m1 := str(c0["message"]), str(c1["message"])
		has0, has1 := false, false
		for _, l := range lines {
			if str(l["message"]) == m0 {
				has0 = true
			}
			if str(l["message"]) == m1 {
				has1 = true
			}
		}
		if err := assertTrue(has0, "debug emitted after set_level"); err != nil {
			return err
		}
		return assertTrue(!has1, "trace still dropped")
	})

	check(&failures, "E2E-LVL-3 [full]", func() error {
		c := caseOf(f, "level-gate", 2)
		mapped := kylinlogger.MapNative(str(c["unknown_level"]))
		if err := eq(mapped, str(c["expect_maps_to"]), "map_native"); err != nil {
			return err
		}
		for _, l := range arr(obj(f)["envelope_levels"]) {
			if str(l) == mapped {
				return nil
			}
		}
		return fmt.Errorf("no invented level")
	})

	// ----------------------------------------------------------------- E3
	check(&failures, "E2E-TRC-1 [core]", func() error {
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		tid := strings.Repeat("a", 32)
		logger.WithTrace(tid, nil, func() { logger.Info("app", "inside", nil) })
		logger.Info("app", "outside", nil)
		logger.Flush()
		lines := readAllLines(ws)
		var inside, outside map[string]any
		for _, l := range lines {
			switch str(l["message"]) {
			case "inside":
				inside = l
			case "outside":
				outside = l
			}
		}
		if inside == nil {
			return fmt.Errorf("inside line present")
		}
		if outside == nil {
			return fmt.Errorf("outside line present")
		}
		if err := eq(inside["trace_id"], tid, "inside trace_id"); err != nil {
			return err
		}
		if err := eq(inside["span_id"], nil, "inside span_id"); err != nil {
			return err
		}
		if err := eq(outside["trace_id"], nil, "outside trace_id"); err != nil {
			return err
		}
		return eq(outside["span_id"], nil, "outside span_id")
	})

	check(&failures, "E2E-TRC-2 [full]", func() error {
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		if err := eq(kylinlogger.PropagationHeaderName(), "X-Trace-Id", "single-sourced header name"); err != nil {
			return err
		}
		tid := strings.Repeat("b", 32)
		span := strings.Repeat("c", 16)
		logger.WithTrace(tid, &span, func() { logger.Info("server", "handled request", nil) })
		logger.Flush()
		var line map[string]any
		for _, l := range readAllLines(ws) {
			if str(l["message"]) == "handled request" {
				line = l
				break
			}
		}
		if line == nil {
			return fmt.Errorf("server line present")
		}
		if err := eq(line["trace_id"], tid, "server trace_id"); err != nil {
			return err
		}
		return eq(line["span_id"], span, "server span_id")
	})

	check(&failures, "E2E-TRC-3 [full]", func() error {
		c := caseOf(f, "trace-context", 1)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		tid := strings.Repeat("d", 32)
		childSpan := str(c["child_span_id"])
		logger.WithTrace(tid, nil, func() {
			logger.WithTrace(tid, &childSpan, func() { logger.Info("app", "nested", nil) })
		})
		logger.Flush()
		var line map[string]any
		for _, l := range readAllLines(ws) {
			if str(l["message"]) == "nested" {
				line = l
				break
			}
		}
		if line == nil {
			return fmt.Errorf("nested line present")
		}
		if err := eq(line["trace_id"], tid, "nested trace_id"); err != nil {
			return err
		}
		return eq(line["span_id"], childSpan, "nested span_id")
	})

	// ----------------------------------------------------------------- E4
	check(&failures, "E2E-DEV-1 [core]", func() error {
		ws := workspace()
		configDir := filepath.Join(ws, "config")
		probe := func() (string, error) {
			out, err := spawnChild("device_probe", map[string]*string{"KYLIN_CONFIG_DIR": &configDir})
			if err != nil {
				return "", err
			}
			const marker = "DEVICE:"
			idx := strings.Index(out, marker)
			if idx < 0 {
				return "", fmt.Errorf("device probe output")
			}
			return strings.TrimSpace(out[idx+len(marker):]), nil
		}
		id1, err := probe()
		if err != nil {
			return err
		}
		id2, err := probe()
		if err != nil {
			return err
		}
		if err := assertTrue(matchesDeviceID(id1), "device_id pattern"); err != nil {
			return err
		}
		return eq(id2, id1, "same persisted device_id across processes")
	})

	check(&failures, "E2E-DEV-2 [full]", func() error {
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		logger.Info("app", "hello", nil)
		logger.Flush()
		lines := readAllLines(ws)
		if len(lines) == 0 {
			return fmt.Errorf("line present")
		}
		line := lines[0]
		if err := assertTrue(matchesDeviceID(str(line["device_id"])), "device_id pattern"); err != nil {
			return err
		}
		host, herr := os.Hostname()
		if herr != nil || host == "" {
			host = os.Getenv("COMPUTERNAME")
		}
		// HOSTNAME is a *shell* variable that is not exported on macOS and on
		// most non-bash shells, so it resolves to "" and every string contains
		// "" — an unguarded check reports a false leak. Assert only when the
		// machine name is actually known.
		if host == "" {
			return nil
		}
		return noRaw(jsonOf(line), []string{host}, "device-id")
	})

	// ----------------------------------------------------------------- E5
	check(&failures, "E2E-RED-1 [core]", func() error {
		c := caseOf(f, "redaction", 0)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		logger.Info(str(c["component"]), str(c["message"]), obj(c["fields"]))
		logger.Flush()
		lines := readAllLines(ws)
		if err := eq(len(lines), 1, "one line"); err != nil {
			return err
		}
		if err := assertEnvelope(lines[0], obj(c["expected"])); err != nil {
			return err
		}
		var forbidden []string
		for _, v := range arr(c["forbidden_raw_values"]) {
			forbidden = append(forbidden, str(v))
		}
		return noRaw(jsonOf(lines[0]), forbidden, "redaction")
	})

	check(&failures, "E2E-RED-2 [core]", func() error {
		c := caseOf(f, "redaction", 1)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		logger.Error(str(c["component"]), str(c["message"]), obj(c["fields"]))
		logger.Flush()
		var joined string
		for _, l := range readAllLines(ws) {
			joined += jsonOf(l) + "\n"
		}
		var forbidden []string
		for _, v := range arr(c["forbidden_raw_values"]) {
			forbidden = append(forbidden, str(v))
		}
		return noRaw(joined, forbidden, "no-leak")
	})

	check(&failures, "E2E-RED-3 [full]", func() error {
		c := caseOf(f, "redaction", 2)
		ws := workspace()
		return withEnv([]envPair{{"KYLINMASK_DIR", nil}, {"KYLINMASK_PROFILE", nil}}, func() error {
			logger := kylinlogger.Init(kylinlogger.InitOptions{
				Service:  service,
				Dest:     "file",
				LogDir:   ws,
				TestMode: boolPtr(false),
			})
			logger.Info(str(c["component"]), str(c["message"]), obj(c["fields"]))
			logger.Flush()
			var joined string
			lines := readAllLines(ws)
			for _, l := range lines {
				joined += jsonOf(l) + "\n"
			}
			if err := noRaw(joined, []string{"raw-secret-xyz"}, "fail-closed"); err != nil {
				return err
			}
			for _, l := range lines {
				if tok, ok := obj(l["fields"])["token"].(string); ok {
					if err := eq(tok, "***", "fail-closed placeholder"); err != nil {
						return err
					}
				}
			}
			return nil
		})
	})

	// ----------------------------------------------------------------- E10
	check(&failures, "E2E-QUE-1 [core]", func() error {
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		const burst = 200
		t0 := time.Now()
		for i := 0; i < burst; i++ {
			logger.Info("app", fmt.Sprintf("burst-%d", i), nil)
		}
		if err := assertTrue(time.Since(t0).Milliseconds() < 2000, "enqueue never blocks"); err != nil {
			return err
		}
		logger.Flush()
		stats := logger.QueueStats()
		lines := readAllLines(ws)
		if err := eq(len(lines), burst-int(stats.Dropped), "oldest dropped counted"); err != nil {
			return err
		}
		return eq(stats.Dropped, stats.OverflowCount, "dropped == overflow_count")
	})

	check(&failures, "E2E-QUE-2 [full]", func() error {
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		for i := 0; i < 25; i++ {
			logger.Info("app", fmt.Sprintf("flush-%d", i), nil)
		}
		logger.Flush()
		return eq(len(readAllLines(ws)), 25, "all flushed lines reached destination")
	})

	// ----------------------------------------------------------------- E6
	check(&failures, "E2E-ROT-1 [core]", func() error {
		c := caseOf(f, "destinations-rotation", 0)
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     str(c["dest"]),
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		for i := 0; i < 20; i++ {
			logger.Info("app", fmt.Sprintf("rot-%d", i), nil)
		}
		logger.Flush()
		keep, _ := c["keep"].(float64)
		entries, err := os.ReadDir(ws)
		if err != nil {
			return err
		}
		var files []string
		for _, e := range entries {
			if isLogFile(e.Name()) {
				files = append(files, e.Name())
			}
		}
		if err := assertTrue(len(files) > 0, "daily log file created"); err != nil {
			return err
		}
		if err := assertTrue(len(files) <= int(keep), fmt.Sprintf("keep <= %d", int(keep))); err != nil {
			return err
		}
		return assertTrue(len(readAllLines(ws)) >= 20, "all 20 lines landed")
	})

	check(&failures, "E2E-ROT-2 [full]", func() error {
		ws := workspace()
		custom := filepath.Join(ws, "custom-logs")
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   custom,
			TestMode: boolPtr(false),
		})
		logger.Info("app", "custom dir", nil)
		logger.Flush()
		today := kylinlogger.IsoDate(time.Now())
		if _, err := os.Stat(filepath.Join(custom, service+"-"+today+".log")); err != nil {
			return fmt.Errorf("override dir used: %v", err)
		}
		return nil
	})

	// ----------------------------------------------------------------- E7
	check(&failures, "E2E-CTN-1 [core]", func() error {
		ws := workspace()
		out, err := spawnChild("ctn_console", map[string]*string{
			"KYLIN_CONTAINER": some("1"),
			"KYLIN_CTN_DIR":   &ws,
		})
		if err != nil {
			return err
		}
		hit := 0
		for _, v := range stdoutEnvelopes(out) {
			if str(v["message"]) == "container line" {
				hit++
			}
		}
		if err := assertTrue(hit > 0, "envelope line on stdout"); err != nil {
			return err
		}
		entries, err := os.ReadDir(ws)
		if err != nil {
			return nil // dir absent -> no log file, pass
		}
		for _, e := range entries {
			if isLogFile(e.Name()) {
				return fmt.Errorf("no log file created in container")
			}
		}
		return nil
	})

	check(&failures, "E2E-CTN-2 [full]", func() error {
		ws := workspace()
		out, err := spawnChild("ctn_fallback", map[string]*string{
			"KYLIN_CONTAINER": some("1"),
			"KYLIN_LOG_DEST":  some("file"),
			"KYLIN_CTN_DIR":   &ws,
		})
		if err != nil {
			return err
		}
		hit := 0
		for _, v := range stdoutEnvelopes(out) {
			if str(v["message"]) == "fallback line" {
				hit++
			}
		}
		return assertTrue(hit > 0, "record not lost — console fallback")
	})

	// ----------------------------------------------------------------- E8
	check(&failures, "E2E-TST-1 [core]", func() error {
		ws := workspace()
		runID := fmt.Sprintf("tst-%d", os.Getpid())
		realDir := filepath.Join(ws, "real-dir")
		runRoot := filepath.Join(os.TempDir(), "kylinlogger", runID)
		_ = os.RemoveAll(runRoot)
		if err := withEnv([]envPair{
			{"KYLIN_TEST_MODE", some("1")},
			{"KYLIN_TEST_RUN_ID", some(runID)},
		}, func() error {
			logger := kylinlogger.Init(kylinlogger.InitOptions{
				Service:  service,
				Dest:     "file",
				LogDir:   realDir,
				TestMode: boolPtr(true),
			})
			logger.Info("app", "test mode line", nil)
			logger.Flush()
			return nil
		}); err != nil {
			return err
		}
		if _, err := os.Stat(realDir); err == nil {
			return fmt.Errorf("real log dir untouched")
		}
		if _, err := os.Stat(runRoot); err != nil {
			return fmt.Errorf("temp run dir exists under {temp}/kylinlogger/")
		}
		return nil
	})

	check(&failures, "E2E-TST-2 [full]", func() error {
		c := caseOf(f, "test-mode", 1)
		runID := fmt.Sprintf("tst-%d", os.Getpid())
		runRoot := filepath.Join(os.TempDir(), "kylinlogger", runID)
		_ = os.RemoveAll(runRoot)
		if err := withEnv([]envPair{
			{"KYLIN_TEST_MODE", some("1")},
			{"KYLIN_TEST_RUN_ID", some(runID)},
		}, func() error {
			logger := kylinlogger.Init(kylinlogger.InitOptions{
				Service:  service,
				Dest:     "file",
				TestMode: boolPtr(true),
			})
			logger.Info("app", "masked in test", obj(c["fields"]))
			logger.Flush()
			return nil
		}); err != nil {
			return err
		}
		var joined string
		for _, l := range readAllLines(runRoot) {
			joined += jsonOf(l) + "\n"
		}
		return noRaw(joined, []string{"test-secret-1", "13800000000"}, "test-mode redaction")
	})

	// ----------------------------------------------------------------- E11
	check(&failures, "E2E-BST-1 [core]", func() error {
		ws := workspace()
		logger := kylinlogger.Init(kylinlogger.InitOptions{
			Service:  service,
			Dest:     "file",
			LogDir:   ws,
			TestMode: boolPtr(false),
		})
		// exactly the app's pre-existing statements — only init changed (ACR-9)
		logger.Info("app", "user updated", nil)
		logger.Error("app", "boom", map[string]any{"code": 500})
		logger.Flush()
		lines := readAllLines(ws)
		if err := eq(len(lines), 2, "two lines"); err != nil {
			return err
		}
		if err := eq(lines[0]["message"], "user updated", "line 0 message"); err != nil {
			return err
		}
		if err := eq(lines[1]["message"], "boom", "line 1 message"); err != nil {
			return err
		}
		if err := eq(obj(lines[1]["fields"])["code"], float64(500), "fields.code"); err != nil {
			return err
		}
		for _, l := range lines {
			for _, field := range envelopeFields {
				if _, ok := l[field]; !ok {
					return fmt.Errorf("line has field %s", field)
				}
			}
		}
		return nil
	})

	check(&failures, "E2E-BST-2 [full]", func() error {
		runID := fmt.Sprintf("tst-%d", os.Getpid())
		runRoot := filepath.Join(os.TempDir(), "kylinlogger", runID)
		_ = os.RemoveAll(runRoot)
		if err := withEnv([]envPair{
			{"KYLIN_TEST_MODE", some("1")},
			{"KYLIN_TEST_RUN_ID", some(runID)},
			{"KYLIN_LOG_LEVEL", nil},
			{"KYLIN_LOG_DEST", nil},
		}, func() error {
			logger := kylinlogger.Init(kylinlogger.InitOptions{Service: service})
			logger.Info("app", "defaults work", nil)
			logger.Debug("app", "dropped at info gate", nil)
			logger.Flush()
			return nil
		}); err != nil {
			return err
		}
		lines := readAllLines(runRoot)
		var hit map[string]any
		for _, l := range lines {
			if str(l["message"]) == "defaults work" {
				hit = l
				break
			}
		}
		if hit == nil {
			return fmt.Errorf("default init logs via env-derived dest")
		}
		if err := eq(hit["level"], "INFO", "default level = info"); err != nil {
			return err
		}
		for _, l := range lines {
			if str(l["message"]) == "dropped at info gate" {
				return fmt.Errorf("info gate default")
			}
		}
		return nil
	})

	check(&failures, "E2E-BST-3 [full]", func() error {
		// one-way dependency: KylinLogger imports KylinMask; no reverse import.
		kmRoot := os.Getenv("KYLINMASK_DIR")
		if kmRoot == "" {
			return fmt.Errorf("KYLINMASK_DIR unset")
		}
		skip := map[string]bool{"target": true, "node_modules": true, ".git": true}
		scanned := 0
		err := filepath.WalkDir(kmRoot, func(p string, d os.DirEntry, err error) error {
			if err != nil {
				return nil
			}
			if scanned > 300 {
				return filepath.SkipAll
			}
			if d.IsDir() {
				if skip[d.Name()] {
					return filepath.SkipDir
				}
				return nil
			}
			name := d.Name()
			if !(strings.HasSuffix(name, ".rs") || strings.HasSuffix(name, ".toml") ||
				strings.HasSuffix(name, ".go") || strings.HasSuffix(name, ".py") ||
				strings.HasSuffix(name, ".ts") || strings.HasSuffix(name, ".js") ||
				strings.HasSuffix(name, ".json")) {
				return nil
			}
			if data, err := os.ReadFile(p); err == nil {
				if strings.Contains(strings.ToLower(string(data)), "kylinlogger") {
					return fmt.Errorf("reverse import in %s", p)
				}
				scanned++
			}
			return nil
		})
		if err != nil {
			return err
		}
		return assertTrue(scanned > 0, "KylinMask sources scanned")
	})

	// -----------------------------------------------------------------
	fmt.Println()
	if len(failures) == 0 {
		fmt.Println("GO CONFORMANCE: ALL GREEN")
		return 0
	}
	fmt.Printf("GO CONFORMANCE: %d FAILED\n", len(failures))
	for _, f := range failures {
		fmt.Printf("  - %s\n", f)
	}
	return 1
}

func main() {
	if mode, ok := os.LookupEnv("KYLIN_CONFORM_CHILD"); ok {
		childMain(mode)
		return
	}
	os.Exit(runSuite())
}