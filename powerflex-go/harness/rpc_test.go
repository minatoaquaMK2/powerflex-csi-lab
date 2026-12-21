//go:build pfshadow

// RPC-level shadow test. No modified SDK or synthetic time. Each scenario
// gets a new gRPC server and Dell mock gateway on the guest's loopback.
package service

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/container-storage-interface/spec/lib/go/csi"
	"github.com/dell/gofsutil"
	sio "github.com/dell/goscaleio"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type rpcCase struct {
	P, Name, Action, Path, Method string
	At                            int // 1-based on the successful trace; zero means site absent
	// An ordinal experiment supplies one common rule for every build. It never
	// consults the candidate's normal trace. The two addressing modes are disjoint.
	Stage   string
	Ordinal int
}

func rpcRun(t *testing.T, plan rpcCase) []byte {
	t.Helper()
	apiVersion = "4.0"
	inducedError = errors.New("")
	sdcMappings = nil
	handler := getHandler()
	obs := &labObserver{}
	var calls, injected atomic.Int64
	var current atomic.Value
	var seen atomic.Int64
	if plan.Ordinal != 0 && plan.At != 0 {
		t.Fatal("ambiguous gateway rule")
	}
	injector := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := int(calls.Add(1))
		hit := plan.At > 0 && n >= plan.At && (n == plan.At || plan.Action == "exhaust") &&
			r.URL.Path == plan.Path && r.Method == plan.Method
		if plan.Ordinal > 0 && current.Load() == plan.Stage && r.URL.Path == plan.Path && r.Method == plan.Method {
			index := int(seen.Add(1))
			hit = index == plan.Ordinal || (index > plan.Ordinal && (plan.Action == "exhaust" || plan.Action == "withdraw"))
		}
		if !hit {
			handler.ServeHTTP(w, r)
			return
		}
		injected.Add(1)
		if plan.Action == "committed" {
			handler.ServeHTTP(httptest.NewRecorder(), r)
		}
		w.Header().Set("Content-Type", "application/json")
		if plan.Action == "empty" || plan.Action == "withdraw" {
			_, _ = w.Write([]byte("[]"))
			return
		}
		w.WriteHeader(503)
		_, _ = w.Write([]byte(`{"message":"shadow unavailable","httpStatusCode":503,"errorCode":6}`))
	})
	gateway := httptest.NewServer(obs.wrap(injector, 0))
	defer gateway.Close()
	sys := &systemArray{ID: arrayID}
	sys.Init()
	systemArrays = map[string]*systemArray{gateway.Listener.Addr().String(): sys}
	admin, e := sio.NewClientWithArgs(gateway.URL, "4.0", 10, true, false, "")
	labMust(e)
	admin.SetToken("unit-fixture")
	admin.SetRequestObserver(obs)
	x := labNew(admin, t.TempDir(), plan.P, labPool)
	listener, e := net.Listen("tcp", "127.0.0.1:0")
	labMust(e)
	server := grpc.NewServer()
	csi.RegisterControllerServer(server, x.svc)
	csi.RegisterNodeServer(server, x.svc)
	done := make(chan struct{})
	go func() { defer close(done); _ = server.Serve(listener) }()
	defer func() { server.Stop(); <-done }()
	conn, e := grpc.NewClient("passthrough:///"+listener.Addr().String(), grpc.WithTransportCredentials(insecure.NewCredentials()))
	labMust(e)
	defer conn.Close()
	ctrl, node := csi.NewControllerClient(conn), csi.NewNodeClient(conn)
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	invoke := func(stage string) (proto.Message, error) {
		switch stage {
		case "C":
			r, e := ctrl.CreateVolume(ctx, &csi.CreateVolumeRequest{Name: x.name,
				Parameters:    map[string]string{KeySystemID: arrayID, KeyStoragePool: x.pool},
				CapacityRange: &csi.CapacityRange{RequiredBytes: labSize}, VolumeCapabilities: []*csi.VolumeCapability{x.cap}})
			if e == nil {
				x.vol = r.GetVolume()
			}
			return r, e
		case "A":
			r, e := ctrl.ControllerPublishVolume(ctx, &csi.ControllerPublishVolumeRequest{VolumeId: x.vol.VolumeId, NodeId: x.host,
				VolumeContext: x.vol.VolumeContext, VolumeCapability: x.cap})
			if e == nil {
				x.pub = r
			}
			return r, e
		case "S":
			return node.NodeStageVolume(ctx, &csi.NodeStageVolumeRequest{VolumeId: x.vol.VolumeId, VolumeContext: x.vol.VolumeContext,
				PublishContext: x.pub.GetPublishContext(), StagingTargetPath: filepath.Join(x.dir, "stage"), VolumeCapability: x.cap})
		case "P":
			return node.NodePublishVolume(ctx, &csi.NodePublishVolumeRequest{VolumeId: x.vol.VolumeId, VolumeContext: x.vol.VolumeContext,
				PublishContext: x.pub.GetPublishContext(), StagingTargetPath: filepath.Join(x.dir, "stage"),
				TargetPath: filepath.Join(x.dir, "target"), VolumeCapability: x.cap})
		}
		panic(stage)
	}
	steps := []labWireStep{}
	var err error
	for _, stage := range strings.Split("CASP", "") {
		for attempt := 0; attempt < 2; attempt++ {
			before := len(obs.snapshot())
			if plan.Ordinal > 0 {
				current.Store(stage)
			}
			var resp proto.Message
			resp, err = invoke(stage)
			step := labWireStep{Stage: stage, Code: status.Code(err).String(), Response: resp, HTTP: obs.snapshot()[before:],
				Mounts: slices.Clone(gofsutil.GOFSMockMounts), Connections: slices.Clone(x.connector.volumes)}
			for _, m := range sdcMappings {
				step.MapIDs = append(step.MapIDs, m.SdcID)
			}
			steps = append(steps, step)
			if attempt == 0 && (plan.Action == "replay" && err == nil || plan.Action == "committed" && err != nil && injected.Load() > 0) {
				continue
			}
			break
		}
		if err != nil {
			break
		}
		if stage == "A" && len(sdcMappings) > 0 {
			x.expose(labVol)
		}
	}
	if plan.At > 0 && injected.Load() == 0 {
		t.Fatal("missed scheduled fault", plan)
	}
	if int64(len(obs.snapshot())) != calls.Load() {
		t.Fatal("wrong SDK count")
	}
	data := labJSON(map[string]any{"protocol": plan.P, "case": plan.Name, "at": plan.At, "injected": injected.Load(),
		"sdk": calls.Load(), "durableVolume": volumeNameToID[labName], "steps": steps})
	return []byte(strings.ReplaceAll(string(data), x.dir, "$CASE"))
}

func TestPFShadow(t *testing.T) {
	labSetup()
	raw, e := os.ReadFile(filepath.Join(os.Getenv("PF_IN"), "scenarios.json"))
	labMust(e)
	var schedule []rpcCase
	labMust(json.Unmarshal(raw, &schedule))
	f := labFile("rpc.jsonl")
	defer f.Close()
	for _, test := range schedule {
		t.Logf("%s %s", test.P, test.Name)
		fmt.Fprintln(f, string(rpcRun(t, test)))
	}
}
