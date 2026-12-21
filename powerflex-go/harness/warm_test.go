//go:build pfshadow

package service

import (
	"encoding/hex"
	"errors"
	"fmt"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"

	"github.com/dell/gofsutil"
	sio "github.com/dell/goscaleio"
	"google.golang.org/grpc/status"
)

// The Dell fixture keeps a single global slice of mappings. Give each
// new, unmapped volume an empty slice. The same service object, its pool
// cache, array metadata, SDK client and all prior create records stay live.
func TestPFWarm(t *testing.T) {
	labSetup()
	f := labFile("warm.jsonl")
	defer f.Close()
	for _, p := range []string{"sdc", "nvme"} {
		t.Run(p, func(t *testing.T) {
			apiVersion = "4.0"
			inducedError = errors.New("")
			obs := &labObserver{}
			server := httptest.NewServer(obs.wrap(getHandler(), 0))
			defer server.Close()
			sys := &systemArray{ID: arrayID}
			sys.Init()
			systemArrays = map[string]*systemArray{server.Listener.Addr().String(): sys}
			admin, e := sio.NewClientWithArgs(server.URL, "4.0", 10, true, false, "")
			labMust(e)
			admin.SetToken("unit-fixture")
			admin.SetRequestObserver(obs)
			x := labNew(admin, t.TempDir(), p, labPool)
			for i := 0; i < 64; i++ {
				x.name = fmt.Sprintf("pf%06d", i)
				id := hex.EncodeToString([]byte(x.name))
				x.vol = nil
				x.pub = nil
				x.connector.volumes = nil
				if i != 0 {
					x.dir = t.TempDir()
					x.svc.privDir = x.dir
					getTargetPathPrefix = func() string { return x.dir + "/" }
					sio.FSDevDirectoryPrefix = x.dir
					gofsutil.GOFSWWNPath = x.dir + "/dev/disk/by-id/nvme-eui."
				}
				gofsutil.GOFSMockMounts = nil
				sdcMappings = nil
				obs.mu.Lock()
				obs.sdk = nil
				obs.wire = nil
				obs.mu.Unlock()
				cached := x.svc.storagePoolIDToName[labPoolID]
				var steps []labWireStep
				for _, stage := range []string{"C", "A", "S", "P"} {
					before := len(obs.snapshot())
					r, err := x.call(stage)
					if err != nil {
						t.Fatalf("volume %d, %s: %v", i, stage, err)
					}
					step := labWireStep{Stage: stage, Code: status.Code(err).String(), Response: r, HTTP: obs.snapshot()[before:],
						Mounts: slices.Clone(gofsutil.GOFSMockMounts), Connections: slices.Clone(x.connector.volumes)}
					for _, m := range sdcMappings {
						step.MapIDs = append(step.MapIDs, m.SdcID)
					}
					steps = append(steps, step)
					if stage == "A" {
						want := labSDC
						if p == "nvme" {
							want = goodSdcIDNVMe
						}
						if !slices.Equal(step.MapIDs, []string{want}) {
							t.Fatal("mapping", step.MapIDs)
						}
						x.expose(id)
					}
				}
				if x.vol.VolumeId != arrayID+"-"+id || x.vol.VolumeContext["StoragePoolName"] != labPool ||
					volumeNameToID[x.name] != id || len(volumeNameToID) != i+1 || len(gofsutil.GOFSMockMounts) != 1 ||
					(cached == labPool) != (i > 0) {
					t.Fatal("inconsistent history", i, x.vol, cached, len(volumeNameToID))
				}
				raw := labJSON(map[string]any{"index": i, "protocol": p, "steps": steps, "cached": cached, "sdk": len(obs.snapshot())})
				fmt.Fprintln(f, strings.ReplaceAll(string(raw), x.dir, "$CASE"))
			}
		})
	}
}
