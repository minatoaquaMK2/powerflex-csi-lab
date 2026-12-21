//go:build pfscale

package service

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"
	"time"

	sio "github.com/dell/goscaleio"
)

// Keep the original host rows and prepend non-matching synthetic rows.
// Serve an identical precomputed body on every list GET in both builds.
// All other paths use the Dell handler. No source fixture is overwritten.
func scaledList(n int) []byte {
	raw, e := os.ReadFile("features/get_sdc_instances.json")
	labMust(e)
	var rows []map[string]any
	labMust(json.Unmarshal(raw, &rows))
	if len(rows) != 11 || n < len(rows) {
		panic("unexpected fixture size")
	}
	if n == len(rows) {
		return raw
	}
	var b bytes.Buffer
	b.WriteString("[")
	template := rows[0]
	for i := len(rows); i < n; i++ {
		template["name"] = fmt.Sprintf("inert-%08d", i)
		template["sdcGuid"] = fmt.Sprintf("INERT-%08d", i)
		template["id"] = fmt.Sprintf("f000%012x", i)
		v, e := json.MarshalIndent(template, "  ", "  ")
		labMust(e)
		b.Write(v)
		b.WriteString(",\n")
	}
	b.Write(bytes.TrimSpace(raw)[1:])
	return b.Bytes()
}

func TestPFScale(t *testing.T) {
	labSetup()
	count := func(key string) int { n, e := strconv.Atoi(os.Getenv(key)); labMust(e); return n }
	n, reps := count("PF_N"), count("PF_REPS")
	apiVersion = "4.0"
	inducedError = errors.New("")
	obs := &labObserver{}
	fromDell := getHandler()
	body := scaledList(n)
	var check []json.RawMessage
	labMust(json.Unmarshal(body, &check))
	if len(check) != n {
		t.Fatal("host count")
	}
	mock := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/relationships/Sdc") {
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write(body)
			return
		}
		fromDell.ServeHTTP(w, r)
	})
	server := httptest.NewServer(obs.wrap(mock, 0))
	defer server.Close()
	sys := &systemArray{ID: arrayID}
	sys.Init()
	systemArrays = map[string]*systemArray{server.Listener.Addr().String(): sys}
	admin, e := sio.NewClientWithArgs(server.URL, "4.0", 10, true, false, "")
	labMust(e)
	admin.SetToken("unit-fixture")
	admin.SetRequestObserver(obs)
	x := labNew(admin, t.TempDir(), "nvme", labPool)
	_, e = x.call("C")
	labMust(e)
	f, e := os.OpenFile(filepath.Join(os.Getenv("PF_OUT"), "scale.csv"), os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0600)
	labMust(e)
	defer f.Close()
	var first, last runtime.MemStats
	var values []int64
	var size, hits, lists int
	for i := -2; i < reps; i++ {
		// Each invocation starts at the same unmapped state. Retain only
		// the Go service, volume receipt and HTTP connection across samples.
		sdcMappings = nil
		obs.mu.Lock()
		obs.wire = nil
		obs.sdk = nil
		obs.mu.Unlock()
		if i == 0 {
			runtime.ReadMemStats(&first)
		}
		start := time.Now()
		_, err := x.call("A")
		elapsed := time.Since(start).Nanoseconds()
		labMust(err)
		trace := obs.snapshot()
		if len(sdcMappings) != 1 || sdcMappings[0].SdcID != goodSdcIDNVMe || !strings.HasSuffix(trace[len(trace)-1].Path, "/action/addMappedHost") {
			t.Fatal("publish effect")
		}
		size = 0
		hits = len(trace)
		lists = 0
		for _, q := range trace {
			if q.Status != 200 {
				t.Fatal(q)
			}
			if strings.HasSuffix(q.Path, "/relationships/Sdc") {
				if q.Bytes != len(body) {
					t.Fatal("truncated response")
				}
				lists++
			}
			size += q.Bytes
		}
		if i >= 0 {
			values = append(values, elapsed)
		}
	}
	runtime.ReadMemStats(&last)
	for i, value := range values {
		_, e := fmt.Fprintf(f, "%s,%d,%s,%d,%d,%d,%d,%d,%d,%d\n", os.Getenv("PF_TAG"), n, os.Getenv("PF_BLOCK"), i,
			hits, lists, len(body), size, value, (last.TotalAlloc-first.TotalAlloc)/uint64(reps))
		labMust(e)
	}
}
