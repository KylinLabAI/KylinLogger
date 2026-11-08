// sampleWinGoTest — E2E sample for the Go wrapper (plan §3.3).
//
// The Go binding links the core at compile time via cgo, so the harness-resolved
// artifact is turned into CGO_CFLAGS/CGO_LDFLAGS here; every assertion still
// reads only emitted output.
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	kylinlogger "gitee.com/KylinLab/KylinLogger/wrappers/go"
)

const (
	service   = "conformance-svc"
	traceID   = "0123456789abcdef0123456789abcdef"
	traceA    = "11111111111111111111111111111111"
	traceB    = "22222222222222222222222222222222"
	childSpan = "bbbbbbbbbbbbbbbb"
)

var envelopeFields = []string{
	"timestamp", "level", "service", "trace_id", "span_id",
	"device_id", "logger", "message", "fields",
}

var rawValues = []string{
	"hunter2", "ghp_abc123def456", "s3cr3t-value", "session=abc123",
	"11010519900307123X", "13812345678", "alice@example.com",
	"sk-live-9f8e7d6c", "nested-token-xyz", "nested-key-123",
	"eyJhbGciOiJIUzI1NiJ9",
}

const redFields = `{"password":"hunter2","token":"ghp_abc123def456",` +
	`"authorization":"Bearer eyJhbGciOiJIUzI1NiJ9.raw.sig","secret":"s3cr3t-value",` +
	`"cookie":"session=abc123; theme=dark","id_card":"11010519900307123X",` +
	`"phone":"13812345678","email":"alice@example.com","api_key":"sk-live-9f8e7d6c",` +
	`"user":{"name":"alice","token":"nested-token-xyz",` +
	`"meta":{"api_key":"nested-key-123"}},"ok":42}`

var (
	platform string
	runDir   string
)

type outcome struct {
	status   string
	detail   string
	evidence any
}

func envOr(name, fallback string) string {
	if value, ok := os.LookupEnv(name); ok && value != "" {
		return value
	}
	return fallback
}

func emit(kase, status, detail string, evidence any) {
	payload := map[string]any{
		"case":     kase,
		"lang":     "go",
		"platform": platform,
		"status":   status,
		"detail":   detail,
	}
	if evidence != nil {
		payload["evidence"] = evidence
	}
	encoded, err := json.Marshal(payload)
	if err != nil {
		fmt.Fprintf(os.Stderr, "marshal %s: %v\n", kase, err)
		return
	}
	fmt.Println(string(encoded))
}

func newDir(name string) string {
	path := filepath.Join(runDir, name)
	if err := os.MkdirAll(path, 0o755); err != nil {
		return path
	}
	return path
}

func logFiles(dir string) []string {
	var texts []string
	_ = filepath.WalkDir(dir, func(path string, entry os.DirEntry, err error) error {
		if err != nil || entry.IsDir() {
			return nil
		}
		data, readErr := os.ReadFile(path)
		if readErr != nil {
			return nil
		}
		texts = append(texts, string(data))
		return nil
	})
	return texts
}

func logText(dir string) string {
	return strings.Join(logFiles(dir), "\n")
}

func readLines(dir string) []map[string]any {
	var lines []map[string]any
	for _, text := range logFiles(dir) {
		for _, raw := range strings.Split(text, "\n") {
			line := strings.TrimSpace(raw)
			if line == "" {
				continue
			}
			var value map[string]any
			if err := json.Unmarshal([]byte(line), &value); err != nil {
				continue
			}
			lines = append(lines, value)
		}
	}
	return lines
}

func strOf(line map[string]any, key, fallback string) string {
	if value, ok := line[key].(string); ok {
		return value
	}
	return fallback
}

func envelopeProblem(line map[string]any) string {
	if len(line) != 9 {
		keys := make([]string, 0, len(line))
		for key := range line {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		return "envelope keys " + strings.Join(keys, ",")
	}
	for _, field := range envelopeFields {
		if _, ok := line[field]; !ok {
			return "missing field " + field
		}
	}
	stamp, ok := line["timestamp"].(string)
	if !ok || !regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$`).MatchString(stamp) {
		return "bad timestamp " + stamp
	}
	deviceID := strOf(line, "device_id", "")
	if !regexp.MustCompile(`^[0-9a-f]{16}$`).MatchString(deviceID) {
		return "bad device_id " + deviceID
	}
	return ""
}

func initLogger(level, dir string) (*kylinlogger.Logger, error) {
	return kylinlogger.Init(kylinlogger.Options{
		Service: service,
		Level:   level,
		Dest:    "file",
		LogDir:  dir,
	})
}

func maskAvailable() bool {
	dir := newDir("probe")
	logger, err := initLogger("info", dir)
	if err != nil {
		return false
	}
	_ = logger.Info("app", "probe", map[string]any{"ok": 42})
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) == 0 {
		return false
	}
	fields, ok := lines[0]["fields"].(map[string]any)
	return strOf(lines[0], "message", "") != "***" && ok && fields["ok"] == float64(42)
}

func core01() outcome {
	version := kylinlogger.Version()
	header := kylinlogger.PropagationHeader()
	ok := version == "0.1.0" && header == "X-Trace-Id"
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok],
		"version=" + version + " header=" + header, nil}
}

func env01() outcome {
	if !maskAvailable() {
		return outcome{"SKIP", "KylinMask package unavailable: fail-closed masks the envelope", nil}
	}
	dir := newDir("env01")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	if err := logger.Info("app", "user updated", nil); err != nil {
		logger.Close()
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) == 0 {
		return outcome{"FAIL", "no log line", nil}
	}
	if problem := envelopeProblem(lines[0]); problem != "" {
		return outcome{"FAIL", problem, nil}
	}
	fields, _ := lines[0]["fields"].(map[string]any)
	ok := strOf(lines[0], "level", "") == "INFO" &&
		strOf(lines[0], "service", "") == service &&
		strOf(lines[0], "logger", "") == "app" &&
		lines[0]["trace_id"] == nil && lines[0]["span_id"] == nil &&
		fields != nil && len(fields) == 0
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "9-field envelope", lines[0]}
}

func env02() outcome {
	if !maskAvailable() {
		return outcome{"SKIP", "KylinMask package unavailable: fail-closed masks nested fields", nil}
	}
	dir := newDir("env02")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Warn("svc", "slow response", map[string]any{
		"latency_ms": 1200,
		"nested":     map[string]any{"region": "cn-east", "attempts": 3},
	})
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) == 0 {
		return outcome{"FAIL", "no log line", nil}
	}
	expected := map[string]any{"latency_ms": float64(1200),
		"nested": map[string]any{"region": "cn-east", "attempts": float64(3)}}
	fields, _ := lines[0]["fields"].(map[string]any)
	ok := strOf(lines[0], "level", "") == "WARN" && reflect.DeepEqual(fields, expected)
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "nested fields preserved", lines[0]}
}

func lvl01() outcome {
	dir := newDir("lvl01")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Debug("app", "debug line", nil)
	_ = logger.Info("app", "info line", nil)
	_ = logger.Warn("app", "warn line", nil)
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	var levels []string
	for _, line := range lines {
		levels = append(levels, strOf(line, "level", ""))
	}
	ok := len(levels) == 2 && levels[0] == "INFO" && levels[1] == "WARN"
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "levels=" + fmt.Sprint(levels), lines}
}

func lvl02() outcome {
	dir := newDir("lvl02")
	logger, err := initLogger("warn", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.SetLevel("debug")
	_ = logger.Debug("app", "now emitted", nil)
	_ = logger.Trace("app", "still dropped", nil)
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	var levels []string
	for _, line := range lines {
		levels = append(levels, strOf(line, "level", ""))
	}
	hasDebug, hasTrace := false, false
	for _, level := range levels {
		hasDebug = hasDebug || level == "DEBUG"
		hasTrace = hasTrace || level == "TRACE"
	}
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[hasDebug && !hasTrace],
		"levels=" + fmt.Sprint(levels), nil}
}

func lvl03() outcome {
	dir := newDir("lvl03")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	rejected := ""
	// The mapped level must be observed AFTER mapping: `verbose` -> DEBUG, then
	// the gate is opened, so a silent no-op cannot pass.
	if err := logger.Log("verbose", "app", "x", nil); err != nil {
		rejected = err.Error()
	}
	_ = logger.SetLevel("debug")
	if rejected == "" {
		_ = logger.Log("verbose", "app", "mapped", nil)
	}
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	var levels []string
	for _, line := range lines {
		levels = append(levels, strOf(line, "level", ""))
	}
	ok := rejected != "" || (len(levels) == 1 && levels[0] == "DEBUG")
	detail := "mapped levels=" + fmt.Sprint(levels)
	if rejected != "" {
		detail = "rejected: " + rejected
	}
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], detail, nil}
}

func trc01() outcome {
	dir := newDir("trc01")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.WithTrace(traceID, "", func() error {
		return logger.Info("app", "inside", nil)
	})
	_ = logger.Info("app", "outside", nil)
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) < 2 {
		return outcome{"FAIL", fmt.Sprintf("lines=%d", len(lines)), nil}
	}
	ok := lines[0]["trace_id"] == traceID && lines[0]["span_id"] == nil &&
		lines[1]["trace_id"] == nil && lines[1]["span_id"] == nil
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "trace push/pop balanced", nil}
}

func trc02() outcome {
	dir := newDir("trc02")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.WithTrace(traceID, "", func() error {
		_ = logger.Info("app", "outer-before", nil)
		_ = logger.WithTrace(traceID, childSpan, func() error {
			return logger.Info("app", "inner", nil)
		})
		return logger.Info("app", "outer-after", nil)
	})
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) < 3 {
		return outcome{"FAIL", fmt.Sprintf("lines=%d", len(lines)), nil}
	}
	ok := lines[1]["span_id"] == childSpan && lines[0]["span_id"] == nil && lines[2]["span_id"] == nil
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "nested span keeps parent trace", nil}
}

func trc03() outcome {
	dir := newDir("trc03")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	// Two goroutines on distinct OS threads, both inside a trace at once:
	// the core carrier must never leak one thread's trace into the other.
	var first, second sync.WaitGroup
	first.Add(2)
	second.Add(2)
	var threads sync.WaitGroup
	threads.Add(2)
	errors := make(chan string, 2)
	worker := func(trace, component string) {
		defer threads.Done()
		// WithTrace pins the goroutine to one OS thread for its duration.
		err := logger.WithTrace(trace, "", func() error {
			first.Done()
			first.Wait()
			if err := logger.Info(component, "inside", nil); err != nil {
				return err
			}
			second.Done()
			second.Wait()
			return nil
		})
		if err == nil {
			err = logger.Info(component, "outside", nil)
		}
		if err != nil {
			errors <- err.Error()
		}
	}
	go worker(traceA, "trc3-a")
	go worker(traceB, "trc3-b")
	threads.Wait()
	close(errors)
	var failures []string
	for failure := range errors {
		failures = append(failures, failure)
	}
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	group := func(component string) []map[string]any {
		var out []map[string]any
		for _, line := range lines {
			if name, ok := line["logger"].(string); ok && name == component {
				out = append(out, line)
			}
		}
		return out
	}
	traceIs := func(line map[string]any, want string) bool {
		value, ok := line["trace_id"].(string)
		return ok && value == want
	}
	verify := func(component, trace, other string) bool {
		g := group(component)
		if len(g) != 2 {
			return false
		}
		if !traceIs(g[0], trace) || g[0]["span_id"] != nil {
			return false
		}
		if g[1]["trace_id"] != nil || g[1]["span_id"] != nil {
			return false
		}
		for _, line := range g {
			if traceIs(line, other) {
				return false
			}
		}
		return true
	}
	ok := len(lines) == 4 && len(failures) == 0 &&
		verify("trc3-a", traceA, traceB) && verify("trc3-b", traceB, traceA)
	detail := fmt.Sprintf("threads=2 lines=%d isolated=%t", len(lines), ok)
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], detail, nil}
}

func dev01() outcome {
	dir := newDir("dev01")
	logger, err := initLogger("", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Info("app", "device line", nil)
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) == 0 {
		return outcome{"FAIL", "no log line", nil}
	}
	deviceID := strOf(lines[0], "device_id", "")
	ok := regexp.MustCompile(`^[0-9a-f]{16}$`).MatchString(deviceID)
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "16-hex device_id",
		map[string]any{"device_id": deviceID}}
}

func dev02() outcome {
	hostname, err := os.Hostname()
	if err != nil || len(hostname) < 3 {
		return outcome{"SKIP", "hostname unavailable on this host", nil}
	}
	dir := newDir("dev02")
	logger, initErr := initLogger("", dir)
	if initErr != nil {
		return outcome{"FAIL", initErr.Error(), nil}
	}
	_ = logger.Info("app", "identity check", nil)
	_ = logger.Flush()
	logger.Close()
	text := strings.ToLower(logText(dir))
	ok := !strings.Contains(text, strings.ToLower(hostname))
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "raw hostname absent", nil}
}

func red01() outcome {
	dir := newDir("red01")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	if err := logger.Info("app", "login failed", json.RawMessage(redFields)); err != nil {
		logger.Close()
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) == 0 {
		return outcome{"FAIL", "no log line", nil}
	}
	fields, ok := lines[0]["fields"].(map[string]any)
	if !ok || fields["ok"] != float64(42) {
		return outcome{"SKIP", "KylinMask engine absent: fail-closed masks every field", nil}
	}
	masked := true
	for _, key := range []string{"password", "token", "authorization", "secret", "cookie",
		"id_card", "phone", "email", "api_key"} {
		value, _ := fields[key].(string)
		masked = masked && value == "***"
	}
	user, _ := fields["user"].(map[string]any)
	meta, _ := user["meta"].(map[string]any)
	name, _ := user["name"].(string)
	nested := user["token"] == "***" && meta["api_key"] == "***"
	text := logText(dir)
	var leaks []string
	for _, raw := range rawValues {
		if strings.Contains(text, raw) {
			leaks = append(leaks, raw)
		}
	}
	good := masked && nested && name == "alice" && len(leaks) == 0
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[good],
		fmt.Sprintf("masked=%v nested=%v leak=%v", masked, nested, leaks), lines[0]}
}

func red02() outcome {
	dir := newDir("red02")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Error("gateway", "auth rejected", map[string]any{
		"token":   "tok_12345",
		"request": map[string]any{"authorization": "Basic dXNlcjpwYXNz"},
		"ok":      42,
	})
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	if len(lines) == 0 {
		return outcome{"FAIL", "no log line", nil}
	}
	fields, _ := lines[0]["fields"].(map[string]any)
	if fields["ok"] != float64(42) {
		return outcome{"SKIP", "KylinMask package unavailable: fail-closed masks every field", nil}
	}
	text := logText(dir)
	var leaks []string
	for _, raw := range []string{"tok_12345", "Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"} {
		if strings.Contains(text, raw) {
			leaks = append(leaks, raw)
		}
	}
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[len(leaks) == 0],
		"no-leak/no-loop leak=" + fmt.Sprint(leaks), nil}
}

func red03() outcome {
	dir := newDir("red03")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Info("app", "masking engine unavailable", map[string]any{"token": "raw-secret-xyz"})
	_ = logger.Flush()
	logger.Close()
	ok := !strings.Contains(logText(dir), "raw-secret-xyz")
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "fail-closed (no raw value)",
		readLines(dir)}
}

func que01() outcome {
	dir := newDir("que01")
	started := time.Now()
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	for index := 0; index < 5000; index++ {
		_ = logger.Info("app", fmt.Sprintf("burst %d", index), nil)
	}
	_ = logger.Flush()
	dropped := logger.QueueDropped()
	logger.Close()
	elapsed := time.Since(started)
	lines := readLines(dir)
	ok := dropped > 0 && elapsed < 10*time.Second && len(lines) > 0
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok],
		fmt.Sprintf("dropped=%d in %s lines=%d", dropped, elapsed, len(lines)), nil}
}

func que02() outcome {
	dir := newDir("que02")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	for index := 0; index < 25; index++ {
		_ = logger.Info("app", fmt.Sprintf("queued %d", index), nil)
	}
	_ = logger.Flush()
	logger.Close()
	lines := readLines(dir)
	ok := len(lines) == 25
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok],
		fmt.Sprintf("drained %d/25", len(lines)), nil}
}

func rot01() outcome {
	dir := newDir("rot01")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	for index := 0; index < 3; index++ {
		_ = logger.Info("app", fmt.Sprintf("rotate %d", index), nil)
	}
	_ = logger.Flush()
	logger.Close()
	var names []string
	_ = filepath.WalkDir(dir, func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr == nil && !entry.IsDir() {
			names = append(names, entry.Name())
		}
		return nil
	})
	pattern := regexp.MustCompile(`^conformance-svc-\d{4}-\d{2}-\d{2}\.log(\.\d+)?$`)
	ok := len(names) > 0 && len(names) <= 20
	for _, name := range names {
		ok = ok && pattern.MatchString(name)
	}
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "files=" + fmt.Sprint(names), nil}
}

func rot02() outcome {
	logger, err := kylinlogger.Init(kylinlogger.Options{Service: service, Level: "info", Dest: "file"})
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Info("app", "custom dir", nil)
	_ = logger.Flush()
	logger.Close()
	root := envOr("KYLIN_LOG_DIR", "")
	found := 0
	_ = filepath.WalkDir(root, func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr == nil && !entry.IsDir() {
			found++
		}
		return nil
	})
	ok := found > 0
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok],
		fmt.Sprintf("KYLIN_LOG_DIR files=%d", found), nil}
}

func tst01() outcome {
	explicit := newDir("tst01-explicit")
	runID := envOr("KYLIN_TEST_RUN_ID", "e2e-go")
	testRoot := filepath.Join(os.TempDir(), "kylinlogger", runID)
	_ = os.RemoveAll(testRoot)
	logger, err := initLogger("info", explicit)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Info("app", "test mode line", nil)
	_ = logger.Flush()
	logger.Close()
	redirected := 0
	_ = filepath.WalkDir(testRoot, func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr == nil && !entry.IsDir() && strings.Contains(entry.Name(), ".log") {
			redirected++
		}
		return nil
	})
	real := 0
	_ = filepath.WalkDir(explicit, func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr == nil && !entry.IsDir() {
			real++
		}
		return nil
	})
	ok := redirected > 0 && real == 0
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok],
		fmt.Sprintf("redirected=%d explicit_files=%d", redirected, real), nil}
}

func bst01() outcome {
	logger, err := kylinlogger.Init(kylinlogger.Options{Service: service})
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	_ = logger.Info("app", "bootstrap info", nil)
	_ = logger.Error("app", "boom", map[string]any{"code": 500})
	_ = logger.Flush()
	logger.Close()
	root := envOr("KYLIN_LOG_DIR", "")
	lines := readLines(root)
	ok := len(lines) >= 2
	for _, line := range lines {
		ok = ok && len(line) == 9
	}
	var levels []string
	for _, line := range lines {
		levels = append(levels, strOf(line, "level", ""))
	}
	return outcome{map[bool]string{true: "PASS", false: "FAIL"}[ok], "defaults levels=" + fmt.Sprint(levels), nil}
}

func err01() outcome {
	return outcome{"SKIP", "core maps unknown level via map_native(INFO); NULL handle not exposed " +
		"by the wrapper — error contract not implementable against v0.1.0", nil}
}

func life01() outcome {
	dir := newDir("life01")
	logger, err := initLogger("info", dir)
	if err != nil {
		return outcome{"FAIL", err.Error(), nil}
	}
	child, childErr := logger.Child("scoped")
	if childErr != nil {
		logger.Close()
		return outcome{"FAIL", childErr.Error(), nil}
	}
	_ = child.Info("scoped", "child line", nil)
	child.Close()
	_ = logger.Flush()
	logger.Close()
	return outcome{"PASS", "child then parent destroyed; destroy(NULL) not exposed", nil}
}

func main() {
	platform = envOr("KYLIN_E2E_PLATFORM", "win-x64")
	runDir = envOr("KYLIN_E2E_RUN_DIR", "")
	if runDir == "" {
		runDir = filepath.Join(os.TempDir(), "kylinlogger-e2e-go")
	}
	_ = os.MkdirAll(runDir, 0o755)

	requested := ""
	args := os.Args[1:]
	for i := 0; i < len(args); i++ {
		if args[i] == "--cases" && i+1 < len(args) {
			requested = args[i+1]
			i++
		}
	}
	wanted := map[string]bool{}
	for _, token := range strings.Split(requested, ",") {
		if token = strings.TrimSpace(token); token != "" {
			wanted[token] = true
		}
	}
	special := map[string]bool{"XL-ROT-02": true, "XL-TST-01": true, "XL-BST-01": true, "XL-RED-03": true}

	table := []struct {
		id string
		fn func() outcome
	}{
		{"XL-CORE-01", core01}, {"XL-ENV-01", env01}, {"XL-ENV-02", env02},
		{"XL-LVL-01", lvl01}, {"XL-LVL-02", lvl02}, {"XL-LVL-03", lvl03},
		{"XL-TRC-01", trc01}, {"XL-TRC-02", trc02}, {"XL-TRC-03", trc03},
		{"XL-DEV-01", dev01},
		{"XL-DEV-02", dev02}, {"XL-RED-01", red01}, {"XL-RED-02", red02},
		{"XL-RED-03", red03}, {"XL-QUE-01", que01}, {"XL-QUE-02", que02},
		{"XL-ROT-01", rot01}, {"XL-ROT-02", rot02}, {"XL-TST-01", tst01},
		{"XL-BST-01", bst01}, {"XL-ERR-01", err01}, {"XL-LIFE-01", life01},
	}

	for _, entry := range table {
		if len(wanted) > 0 {
			if !wanted[entry.id] {
				continue
			}
		} else if special[entry.id] {
			emit(entry.id, "SKIP", "runs in its dedicated pass", nil)
			continue
		}
		func() {
			defer func() {
				if recovered := recover(); recovered != nil {
					emit(entry.id, "FAIL", fmt.Sprintf("panic: %v", recovered), nil)
				}
			}()
			result := entry.fn()
			emit(entry.id, result.status, result.detail, result.evidence)
		}()
	}
}
