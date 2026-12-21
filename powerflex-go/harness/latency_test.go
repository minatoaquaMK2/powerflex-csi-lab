//go:build pfbench

package service

import (
	"errors"
	"fmt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"testing"
	"time"

	"github.com/dell/gofsutil"
	sio "github.com/dell/goscaleio"
	ty "github.com/dell/goscaleio/types/v1"
)

// Measured wall-clock times, in a different process than virtual time.
// A sample is the sum of timings for the four public Go methods. The mock
// array, SDK, HTTP, observers, and local fake connector/mount logic are inside.
// Recreating the mock and making a local device visible are outside.
func TestPFLatency(t *testing.T) {
	labSetup()
	tag, block := os.Getenv("PF_TAG"), os.Getenv("PF_BLOCK")
	n, e := strconv.Atoi(os.Getenv("PF_REPS"))
	labMust(e)
	delay, e := strconv.Atoi(os.Getenv("PF_DELAY"))
	labMust(e)
	f, e := os.OpenFile(filepath.Join(os.Getenv("PF_OUT"), "samples.csv"), os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0600)
	labMust(e)
	defer f.Close()
	protocols := []string{"sdc", "nvme"}
	bi, _ := strconv.Atoi(block)
	if bi%2 == 1 {
		protocols = []string{"nvme", "sdc"}
	}
	for _, p := range protocols {
		obs := &labObserver{}
		apiVersion = "4.0"
		inducedError = errors.New("")
		server := httptest.NewServer(obs.wrap(getHandler(), time.Duration(delay)*time.Microsecond))
		admin, e := sio.NewClientWithArgs(server.URL, "4.0", 10, true, false, "")
		labMust(e)
		admin.SetToken("unit-fixture")
		admin.SetRequestObserver(obs)
		for i := -1; i < n; i++ {
			_ = getHandler()
			sys := &systemArray{ID: arrayID}
			sys.Init()
			systemArrays = map[string]*systemArray{server.Listener.Addr().String(): sys}
			obs.mu.Lock()
			obs.sdk = nil
			obs.wire = nil
			obs.mu.Unlock()
			x := labNew(admin, t.TempDir(), p, labPool)
			var ns [4]int64
			for j, stage := range []string{"C", "A", "S", "P"} {
				start := time.Now()
				_, err := x.call(stage)
				ns[j] = time.Since(start).Nanoseconds()
				if err != nil {
					t.Fatalf("%s %s: %v", p, stage, err)
				}
				if stage == "A" {
					want := labSDC
					if p == "nvme" {
						want = goodSdcIDNVMe
					}
					if len(sdcMappings) != 1 || sdcMappings[0].SdcID != want {
						t.Fatal("wrong mapping")
					}
					x.expose(labVol)
				}
			}
			trace := obs.snapshot()
			if len(gofsutil.GOFSMockMounts) != 1 || x.vol.VolumeContext["StoragePoolName"] != labPool ||
				x.vol.VolumeContext["InstallationID"] != labInstall || x.vol.CapacityBytes != labSize {
				t.Fatal("wrong outcome")
			}
			body := 0
			for _, q := range trace {
				if q.Status != 200 {
					t.Fatal("unexpected HTTP status")
				}
				body += q.Bytes
			}
			if i >= 0 {
				_, err := fmt.Fprintf(f, "%s,%s,%d,%s,%d,%d,%d,%d,%d,%d,%d\n", tag, p, delay, block, i, len(trace), body, ns[0], ns[1], ns[2], ns[3])
				labMust(err)
			}
		}
		server.Close()
	}
}

// Pin the per-unmapped-read byte offset in the upstream fixture explicitly.
// This runs in a fresh process, outside all latency samples.
func TestPFEmptyMappingEncoding(t *testing.T) {
	sdcMappingsID = ""
	sdcMappings = nil
	nilCase := getSdcMappings(labVol)
	sdcMappings = append(sdcMappings, ty.MappedSdcInfo{})
	_ = getHandler()
	warmCase := getSdcMappings(labVol)
	if nilCase != "null" || warmCase != "[]" {
		t.Fatalf("unexpected labels %q %q", nilCase, warmCase)
	}
	t.Logf("cold=%s, warmed=%s", nilCase, warmCase)
}
