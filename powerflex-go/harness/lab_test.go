// Test-only CSI client, independent of every patch. Run as its own test process.
// No live PowerFlex, Kubernetes, NVMe or mount operations.
package service

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/container-storage-interface/spec/lib/go/csi"
	"github.com/dell/csmlog"
	"github.com/dell/gobrick"
	"github.com/dell/gofsutil"
	"github.com/dell/gonvme"
	sio "github.com/dell/goscaleio"
	"github.com/dell/goscaleio/api"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

const (
	labName    = "pf-lab01" // upstream mock encodes eight bytes into 16 hex digits
	labPool    = "viki_pool_HDD_20181031"
	labPoolID  = "e65f9c2700000000"
	labInstall = "1c078b073d75512c"
	labSize    = 8 << 30
	labSDC     = "d0f055a700000000"
)

var labVol = hex.EncodeToString([]byte(labName))

type labHTTP struct {
	Method string          `json:"method"`
	Path   string          `json:"path"`
	Status int             `json:"status"`
	Bytes  int             `json:"bytes"`
	Body   json.RawMessage `json:"body,omitempty"`
}
type labObserver struct {
	mu   sync.Mutex
	sdk  []api.RequestObservation
	wire []labHTTP
}

func (o *labObserver) ObserveRequest(v api.RequestObservation) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.sdk = append(o.sdk, v)
}
func (o *labObserver) snapshot() []labHTTP {
	o.mu.Lock()
	defer o.mu.Unlock()
	if len(o.wire) != len(o.sdk) {
		panic(fmt.Sprintf("SDK vs HTTP %d/%d", len(o.sdk), len(o.wire)))
	}
	for i, e := range o.wire {
		s := o.sdk[i]
		if s.Method != e.Method || s.StatusCode != e.Status {
			panic(fmt.Sprintf("SDK vs HTTP mismatch %+v %+v", e, s))
		}
	}
	return slices.Clone(o.wire)
}
func (o *labObserver) wrap(h http.Handler, rtt time.Duration) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if rtt > 0 {
			time.Sleep(rtt)
		}
		rec := httptest.NewRecorder()
		var body []byte
		if r.Body != nil && r.Method == "POST" {
			body, _ = io.ReadAll(r.Body)
			r.Body.Close()
			r.Body = io.NopCloser(strings.NewReader(string(body)))
		}
		h.ServeHTTP(rec, r)
		o.mu.Lock()
		o.wire = append(o.wire, labHTTP{r.Method, r.URL.Path, rec.Code, rec.Body.Len(), body})
		o.mu.Unlock()
		for k, v := range rec.Header() {
			w.Header()[k] = v
		}
		w.WriteHeader(rec.Code)
		_, _ = w.Write(rec.Body.Bytes())
	})
}

type labConnector struct {
	mockNVMeTCPConnector
	volumes []gobrick.NVMeVolumeInfo
	fail    bool
}

func (c *labConnector) ConnectVolume(ctx context.Context, v gobrick.NVMeVolumeInfo, b bool) (gobrick.Device, error) {
	c.volumes = append(c.volumes, v)
	if c.fail {
		return gobrick.Device{}, errors.New("lab: connector unavailable")
	}
	return c.mockNVMeTCPConnector.ConnectVolume(ctx, v, b)
}

type labClient struct {
	svc                   *service
	dir, host, name, pool string
	cap                   *csi.VolumeCapability
	vol                   *csi.Volume
	pub                   *csi.ControllerPublishVolumeResponse
	connector             *labConnector
}

func labMust(e error) {
	if e != nil {
		panic(e)
	}
}
func labJSON(v any) []byte { b, e := json.Marshal(v); labMust(e); return b }
func labFile(name string) *os.File {
	dst := os.Getenv("PF_OUT")
	if dst == "" {
		panic("set PF_OUT to an empty scratch directory")
	}
	f, e := os.Create(filepath.Join(dst, name))
	labMust(e)
	return f
}
func labSetup() {
	unitTestEmulateBlockDevice = true
	csmlog.SetLevel(csmlog.FatalLevel)
	gofsutil.UseMockFS()
	sio.SCINIMockMode = true
}
func labNew(admin *sio.Client, dir, protocol, pool string) *labClient {
	sys := sio.NewSystem(admin)
	sys.System.ID = arrayID
	cn := &labConnector{}
	s := &service{opts: Opts{defaultSystemID: arrayID, arrays: map[string]*ArrayConnectionData{arrayID: {SystemID: arrayID}}},
		adminClients: map[string]*sio.Client{arrayID: admin}, systems: map[string]*sio.System{arrayID: sys},
		platformInfos:       map[string]*PlatformInfo{arrayID: {SystemID: arrayID, ArrayVersion: 4.0}},
		storagePoolIDToName: map[string]string{}, connectedSystemNameToID: map[string]string{},
		volumePrefixToSystems: map[string][]string{}, nvmeTargetNqn: map[string]string{},
		useNVME: protocol == "nvme", nvmeLib: gonvme.NewMockNVMe(nil), nvmeConnector: cn, privDir: dir}
	node := goodNodeID
	if s.useNVME {
		node = goodNodeIDNVMe
	}
	sio.FSDevDirectoryPrefix = dir
	gofsutil.GOFSMockMounts = nil
	gofsutil.GOFSMockWWNToDevice = map[string]string{}
	gofsutil.GOFSWWNPath = filepath.Join(dir, "dev/disk/by-id/nvme-eui.")
	getTargetPathPrefix = func() string { return dir + "/" }
	cap := &csi.VolumeCapability{AccessType: &csi.VolumeCapability_Block{Block: &csi.VolumeCapability_BlockVolume{}},
		AccessMode: &csi.VolumeCapability_AccessMode{Mode: csi.VolumeCapability_AccessMode_SINGLE_NODE_WRITER}}
	return &labClient{svc: s, dir: dir, host: node, cap: cap, pool: pool, name: labName, connector: cn}
}

// Make an emulated local device visible only after the backend actually acquired a mapping.
func (x *labClient) expose(id string) {
	ng, e := buildNGUID(id, arrayID)
	labMust(e)
	dir := filepath.Join(x.dir, "dev/disk/by-id")
	labMust(os.MkdirAll(dir, 0700))
	dev := filepath.Join(x.dir, "block")
	labMust(os.WriteFile(dev, nil, 0600))
	nm := "emc-vol-" + arrayID + "-" + id
	if x.svc.useNVME {
		nm = "nvme-eui." + ng
		gofsutil.GOFSMockWWNToDevice[ng] = dev
	}
	e = os.Symlink(dev, filepath.Join(dir, nm))
	if !errors.Is(e, os.ErrExist) {
		labMust(e)
	}
}
func (x *labClient) call(stage string) (proto.Message, error) {
	ctx := context.Background()
	switch stage {
	case "C":
		req := &csi.CreateVolumeRequest{Name: x.name, Parameters: map[string]string{KeySystemID: arrayID, KeyStoragePool: x.pool},
			CapacityRange: &csi.CapacityRange{RequiredBytes: labSize}, VolumeCapabilities: []*csi.VolumeCapability{x.cap}}
		r, e := x.svc.CreateVolume(ctx, req)
		if e == nil {
			x.vol = r.GetVolume()
		}
		return r, e
	case "A":
		r, e := x.svc.ControllerPublishVolume(ctx, &csi.ControllerPublishVolumeRequest{VolumeId: x.vol.VolumeId, NodeId: x.host,
			VolumeContext: x.vol.VolumeContext, VolumeCapability: x.cap})
		if e == nil {
			x.pub = r
		}
		return r, e
	case "S":
		return x.svc.NodeStageVolume(ctx, &csi.NodeStageVolumeRequest{VolumeId: x.vol.VolumeId, VolumeContext: x.vol.VolumeContext,
			PublishContext: x.pub.GetPublishContext(), StagingTargetPath: filepath.Join(x.dir, "stage"), VolumeCapability: x.cap})
	case "P":
		return x.svc.NodePublishVolume(ctx, &csi.NodePublishVolumeRequest{VolumeId: x.vol.VolumeId, VolumeContext: x.vol.VolumeContext,
			PublishContext: x.pub.GetPublishContext(), StagingTargetPath: filepath.Join(x.dir, "stage"), TargetPath: filepath.Join(x.dir, "target"),
			VolumeCapability: x.cap})
	default:
		panic(stage)
	}
}

type labWireStep struct {
	Stage       string                   `json:"stage"`
	Code        string                   `json:"code"`
	Response    any                      `json:"response"`
	HTTP        []labHTTP                `json:"http"`
	Mounts      []gofsutil.Info          `json:"mounts,omitempty"`
	Connections []gobrick.NVMeVolumeInfo `json:"connections,omitempty"`
	MapIDs      []string                 `json:"mapped,omitempty"`
	NS          int64                    `json:"ns"`
}

func TestPFWire(t *testing.T) {
	labSetup()
	f := labFile("wire.jsonl")
	defer f.Close()
	for _, p := range []string{"sdc", "nvme"} {
		t.Run(p, func(t *testing.T) {
			obs := &labObserver{}
			apiVersion = "4.0"
			inducedError = errors.New("")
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
			steps := []labWireStep{}
			for _, stage := range strings.Split("CASP", "") {
				before := len(obs.snapshot())
				start := time.Now()
				r, err := x.call(stage)
				ns := time.Since(start).Nanoseconds()
				step := labWireStep{Stage: stage, Code: status.Code(err).String(), Response: r, HTTP: obs.snapshot()[before:],
					NS: ns, Mounts: slices.Clone(gofsutil.GOFSMockMounts), Connections: slices.Clone(x.connector.volumes)}
				for _, m := range sdcMappings {
					step.MapIDs = append(step.MapIDs, m.SdcID)
				}
				steps = append(steps, step)
				if err != nil {
					t.Fatalf("%s error %v. %s", stage, err, labJSON(step))
				}
				if stage == "C" {
					v := x.vol
					if v.VolumeId != arrayID+"-"+labVol || v.CapacityBytes != labSize || v.VolumeContext["StoragePoolName"] != labPool ||
						v.VolumeContext["InstallationID"] != labInstall || v.VolumeContext["StoragePoolID"] != labPoolID ||
						v.VolumeContext["Name"] != labName || v.VolumeContext["StorageSystem"] != arrayID {
						t.Fatalf("receipt %s", labJSON(v))
					}
				}
				if stage == "A" {
					want := labSDC
					if p == "nvme" {
						want = goodSdcIDNVMe
					}
					if !slices.Equal(step.MapIDs, []string{want}) {
						t.Fatalf("mappings %s", labJSON(step))
					}
					x.expose(labVol)
				}
			}
			if len(gofsutil.GOFSMockMounts) != 1 {
				t.Fatalf("mounts %+v", gofsutil.GOFSMockMounts)
			}
			row := labJSON(map[string]any{"protocol": p, "steps": steps, "sdk": len(obs.sdk)})
			fmt.Fprintln(f, strings.ReplaceAll(string(row), x.dir, "$CASE"))
		})
	}
}
