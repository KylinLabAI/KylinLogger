// Go wrapper smoke — thin glue over the core. Assertions are driven by the
// shared conformance fixture (KYLIN_CONF_*, injected by `scripts/build.py test`).
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"gitee.com/KylinLab/KylinLogger/wrappers/go"
)

var fallbackFields = []string{"timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields"}

var deviceIDRe = regexp.MustCompile(`^[0-9a-f]{16}$`)

func env(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func main() {
	service := env("KYLIN_CONF_SERVICE", "go-conformance")
	fieldsEnv := os.Getenv("KYLIN_CONF_FIELDS")
	var fieldNames []string
	if fieldsEnv != "" {
		fieldNames = strings.Split(fieldsEnv, ",")
	} else {
		fieldNames = fallbackFields
	}
	secret := env("KYLIN_CONF_SECRET", "s3cret-raw-value-xyz")
	denyKey := env("KYLIN_CONF_DENY_KEY", "password")
	mask := env("KYLIN_CONF_MASK", "***")

	if kylinlogger.PropagationHeader() != "X-Trace-Id" {
		panic("propagation header mismatch")
	}
	dir, err := os.MkdirTemp("", "kylinlogger-go-smoke-")
	if err != nil {
		panic(err)
	}
	defer os.RemoveAll(dir)

	logger, err := kylinlogger.Init(kylinlogger.Options{Service: service, Dest: "file", LogDir: dir})
	if err != nil {
		panic(err)
	}
	func() {
		defer logger.Close()
		_ = logger.WithTrace(strings.Repeat("a", 32), strings.Repeat("b", 16), func() error {
			return logger.Info("component", "user updated", map[string]any{denyKey: secret, "user_id": 42})
		})
		child, err := logger.Child("scoped")
		if err != nil {
			panic(err)
		}
		_ = child.Warn("scoped", "from child", nil)
		child.Close()
		if err := logger.Flush(); err != nil {
			panic(err)
		}
	}()

	var text strings.Builder
	err = filepath.Walk(dir, func(p string, info os.FileInfo, err error) error {
		if err != nil || info.IsDir() {
			return err
		}
		b, rerr := os.ReadFile(p)
		if rerr != nil {
			return rerr
		}
		text.Write(b)
		text.WriteString("\n")
		return nil
	})
	if err != nil {
		panic(err)
	}
	if strings.Contains(text.String(), secret) {
		panic("RAW SECRET LEAKED in Go wrapper output")
	}
	first := strings.SplitN(strings.TrimSpace(text.String()), "\n", 2)[0]
	var obj map[string]any
	if err := json.Unmarshal([]byte(first), &obj); err != nil {
		panic(err)
	}
	for _, f := range fieldNames {
		if _, ok := obj[f]; !ok {
			panic("missing envelope field: " + f)
		}
	}
	if obj["service"] != service {
		panic("service mismatch")
	}
	if obj["trace_id"] != strings.Repeat("a", 32) {
		panic("trace_id not bound")
	}
	if obj["span_id"] != strings.Repeat("b", 16) {
		panic("span_id not bound")
	}
	if dev, ok := obj["device_id"].(string); !ok || !deviceIDRe.MatchString(dev) {
		panic("device_id not 16-hex")
	}
	if fm, ok := obj["fields"].(map[string]any); !ok || fm[denyKey] != mask {
		panic("deny-listed field not masked")
	}
	fmt.Println("OK — go wrapper: envelope(9) + trace bind + flush + no-leak verified")
}
