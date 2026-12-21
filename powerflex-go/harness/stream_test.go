//go:build pfstream

// 64 fresh names, one persistent Controller + Node server and one CSI
// connection. Stop timing before normalization and writing trace files.
package service

import (
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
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

func TestPFStream(t *testing.T) {
	labSetup()
	tag, p := os.Getenv("PF_TAG"), os.Getenv("PF_PROTO")
	block, e := strconv.Atoi(os.Getenv("PF_BLOCK"))
	labMust(e)
	us, e := strconv.Atoi(os.Getenv("PF_DELAY"))
	labMust(e)
	apiVersion = "4.0"
	inducedError = errors.New("")
	sdcMappings = nil
	obs := &labObserver{}
	gateway := httptest.NewServer(obs.wrap(getHandler(), time.Duration(us)*time.Microsecond))
	defer gateway.Close()
	sys := &systemArray{ID: arrayID}
	sys.Init()
	systemArrays = map[string]*systemArray{gateway.Listener.Addr().String(): sys}
	admin, e := sio.NewClientWithArgs(gateway.URL, "4.0", 10, true, false, "")
	labMust(e)
	admin.SetToken("unit-fixture")
	admin.SetRequestObserver(obs)
	const count = 64
	dirs := [count]string{}
	for i := range dirs {
		dirs[i] = t.TempDir()
	}
	x := labNew(admin, dirs[0], p, labPool)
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
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	invoke := func(stage string) (proto.Message, error) {
		switch stage {
		case "C":
			r, err := ctrl.CreateVolume(ctx, &csi.CreateVolumeRequest{Name: x.name, Parameters: map[string]string{KeySystemID: arrayID, KeyStoragePool: x.pool}, CapacityRange: &csi.CapacityRange{RequiredBytes: labSize}, VolumeCapabilities: []*csi.VolumeCapability{x.cap}})
			if err == nil {
				x.vol = r.GetVolume()
			}
			return r, err
		case "A":
			r, err := ctrl.ControllerPublishVolume(ctx, &csi.ControllerPublishVolumeRequest{VolumeId: x.vol.VolumeId, NodeId: x.host, VolumeContext: x.vol.VolumeContext, VolumeCapability: x.cap})
			if err == nil {
				x.pub = r
			}
			return r, err
		case "S":
			return node.NodeStageVolume(ctx, &csi.NodeStageVolumeRequest{VolumeId: x.vol.VolumeId, VolumeContext: x.vol.VolumeContext, PublishContext: x.pub.GetPublishContext(), StagingTargetPath: filepath.Join(x.dir, "stage"), VolumeCapability: x.cap})
		case "P":
			return node.NodePublishVolume(ctx, &csi.NodePublishVolumeRequest{VolumeId: x.vol.VolumeId, VolumeContext: x.vol.VolumeContext, PublishContext: x.pub.GetPublishContext(), StagingTargetPath: filepath.Join(x.dir, "stage"), TargetPath: filepath.Join(x.dir, "target"), VolumeCapability: x.cap})
		}
		panic(stage)
	}
	type item struct {
		Index   int           `json:"index"`
		Elapsed int64         `json:"ns"`
		Cached  string        `json:"cached"`
		SDK     int           `json:"sdk"`
		Steps   []labWireStep `json:"steps"`
	}
	var volumes [count]item
	started := time.Now()
	for i, dir := range dirs {
		start := time.Now()
		x.dir = dir
		x.svc.privDir = dir
		getTargetPathPrefix = func() string { return dir + "/" }
		sio.FSDevDirectoryPrefix = dir
		gofsutil.GOFSWWNPath = dir + "/dev/disk/by-id/nvme-eui."
		x.name = fmt.Sprintf("pf%06d", i)
		id := hex.EncodeToString([]byte(x.name))
		x.vol = nil
		x.pub = nil
		x.connector.volumes = nil
		gofsutil.GOFSMockMounts = nil
		sdcMappings = nil
		obs.mu.Lock()
		obs.sdk = nil
		obs.wire = nil
		obs.mu.Unlock()
		v := &volumes[i]
		v.Index = i
		v.Cached = x.svc.storagePoolIDToName[labPoolID]
		for _, stage := range []string{"C", "A", "S", "P"} {
			before := len(obs.snapshot())
			t0 := time.Now()
			r, err := invoke(stage)
			ns := time.Since(t0).Nanoseconds()
			if err != nil {
				t.Fatalf("%s/%d/%s: %v", p, i, stage, err)
			}
			step := labWireStep{Stage: stage, Code: status.Code(err).String(), Response: r, HTTP: obs.snapshot()[before:], NS: ns,
				Mounts: slices.Clone(gofsutil.GOFSMockMounts), Connections: slices.Clone(x.connector.volumes)}
			for _, m := range sdcMappings {
				step.MapIDs = append(step.MapIDs, m.SdcID)
			}
			v.Steps = append(v.Steps, step)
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
		v.SDK = len(obs.snapshot())
		if x.vol.VolumeId != arrayID+"-"+id || volumeNameToID[x.name] != id || len(volumeNameToID) != i+1 ||
			x.vol.VolumeContext["StoragePoolName"] != labPool || x.vol.VolumeContext["InstallationID"] != labInstall ||
			x.vol.CapacityBytes != labSize || len(gofsutil.GOFSMockMounts) != 1 || (v.Cached == labPool) != (i > 0) {
			t.Fatal("receipt", i, x.vol)
		}
		v.Elapsed = time.Since(start).Nanoseconds()
	}
	elapsed := time.Since(started).Nanoseconds()
	f, e := os.OpenFile(filepath.Join(os.Getenv("PF_OUT"), "stream.jsonl"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0600)
	labMust(e)
	defer f.Close()
	// Normalize only the current case directory, retaining volume IDs and every HTTP event.
	rows := make([]string, count)
	for i, v := range volumes {
		rows[i] = strings.ReplaceAll(string(labJSON(v)), dirs[i], "$CASE")
	}
	header := labJSON(map[string]any{"tag": tag, "protocol": p, "block": block, "delay_us": us, "ns": elapsed})
	_, e = fmt.Fprintf(f, "%s,\"volumes\":[%s]}\n", header[:len(header)-1], strings.Join(rows, ","))
	labMust(e)
}
