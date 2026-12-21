//go:build pfdst && pfedge

package service

import (
	"fmt"
	"net/http"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/dell/gofsutil"
	sio "github.com/dell/goscaleio"
)

// An extra check is a harness experiment only. The stronger checker is handed
// an authoritative local host ID. Neither the driver nor the SDK gains a new API.
func TestPFEdge(t *testing.T) {
	labSetup()
	f := labFile("edge.jsonl")
	defer f.Close()
	synctest.Test(t, func(t *testing.T) {
		for _, p := range []string{"sdc", "nvme"} {
			for _, fault := range []string{"healthy", "secondList", "before", "checked", "after"} {
				if p == "sdc" && fault == "secondList" {
					continue
				}
				g := &labGateway{labCase: labCase{ID: p + "/" + fault, Protocol: p, RTT: 1000}, row: labRow{ID: p + "/" + fault}}
				admin, e := sio.NewClientWithArgs("http://pf.invalid", "4.0", 0, true, false, "")
				labMust(e)
				admin.SetToken("unit-fixture")
				admin.SetRequestObserver(&g.obs)
				gateway := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
					// Service is down only between the first host list and volume status.
					if fault == "secondList" && g.stage == "A" && g.hostSeen && !g.volumeSeen && strings.HasSuffix(r.URL.Path, "/relationships/Sdc") {
						g.op("byName/503")
						status, obj := labFail(503, "name lookup temporarily unavailable")
						w.Header().Set("Content-Type", "application/json")
						w.WriteHeader(status)
						_, _ = w.Write(labJSON(obj))
						return
					}
					g.ServeHTTP(w, r)
				})
				admin.LabTransport(labTransport{g.obs.wrap(gateway, time.Millisecond)})
				x := labNew(admin, t.TempDir(), p, "Gold")
				g.init(x)
				if !g.attempt("C", true) {
					t.Fatal("setup: create")
				}
				var probe any
				stop := false
				if g.attempt("A", true) {
					if !g.attempt("S", true) {
						t.Fatal("setup: stage")
					}
					x.expose(labVol)
					if fault == "before" || fault == "checked" {
						g.owner = ownerOther
					}
					if fault == "checked" || fault == "after" || fault == "healthy" {
						g.stage = "P"
						g.ops = nil
						v, err := x.svc.getVolByID(labVol, arrayID)
						labMust(err)
						probe = v.MappedSdcInfo
						stop = len(v.MappedSdcInfo) != 1 || v.MappedSdcInfo[0].SdcID != g.host
					}
					if fault == "after" {
						g.owner = ownerOther
					}
					if !stop {
						g.attempt("P", true)
					}
				}
				g.row.Calls = len(g.obs.snapshot())
				n := len(gofsutil.GOFSMockMounts)
				row := labObj{"p": p, "fault": fault, "trace": g.row, "extraRead": probe, "stopped": stop, "binds": n,
					"owner": g.owner, "node": g.host, "violation": n > 0 && g.owner != g.host}
				fmt.Fprintln(f, string(labJSON(row)))
			}
		}
	})
}
