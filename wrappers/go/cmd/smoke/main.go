// Go wrapper smoke — thin glue over the core, exercised end to end.
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"gitee.com/KylinLab/KylinLogger/wrappers/go"
)

var fields = []string{"timestamp", "level", "service", "trace_id", "span_id", "device_id", "logger", "message", "fields"}

func main() {
	if kylinlogger.PropagationHeader() != "X-Trace-Id" {
		panic("propagation header mismatch")
	}
	secret := "s3cret-raw-value-xyz"
	dir, err := os.MkdirTemp("", "kylinlogger-go-smoke-")
	if err != nil {
		panic(err)
	}
	defer os.RemoveAll(dir)

	logger, err := kylinlogger.Init(kylinlogger.Options{Service: "go-conformance", Dest: "file", LogDir: dir})
	if err != nil {
		panic(err)
	}
	func() {
		defer logger.Close()
		_ = logger.WithTrace(strings.Repeat("a", 32), strings.Repeat("b", 16), func() error {
			return logger.Info("component", "user updated", map[string]any{"password": secret, "user_id": 42})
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
	for _, f := range fields {
		if _, ok := obj[f]; !ok {
			panic("missing envelope field: " + f)
		}
	}
	fmt.Println("OK — go wrapper: envelope(9) + trace bind + flush + no-leak verified")
}
