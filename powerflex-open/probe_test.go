package service

import (
	"errors"
	"fmt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strconv"
	"testing"
	"time"

	"github.com/dell/csmlog"
	"github.com/dell/gofsutil"
	sio "github.com/dell/goscaleio"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Used only in an isolated test process. Populate before starting any timer.
func openPopulate(root string, n int) {
	if n <= 1 {
		return
	}
	dir := filepath.Join(root, "dev/disk/by-id")
	labMust(os.MkdirAll(dir, 0700))
	for i := 1; i < n; i++ {
		dev := filepath.Join(root, fmt.Sprintf("other-%d", i))
		labMust(os.WriteFile(dev, nil, 0600))
		labMust(os.Symlink(dev, filepath.Join(dir, fmt.Sprintf("emc-vol-%s-%016x", arrayID, i))))
	}
}

func TestOpenOracle(t *testing.T) {
	labSetup()
	root := t.TempDir()
	sio.FSDevDirectoryPrefix = root
	dir := filepath.Join(root, "dev/disk/by-id")
	target := func(sys, vol string) string { return filepath.Join(dir, "emc-vol-"+sys+"-"+vol) }
	path := target(arrayID, labVol)
	check := func(name, sys, vol string) {
		var want *sio.SdcMappedVolume
		rows, _ := sio.GetLocalVolumeMap()
		for _, r := range rows {
			if r.MdmID == sys && r.VolumeID == vol {
				want = r
				break
			}
		}
		var wantErr error
		if want == nil {
			wantErr = status.Errorf(codes.Unavailable, "volume: %s on system: %s not published to node", vol, sys)
		}
		got, err := getMappedVol(vol, sys)
		if !reflect.DeepEqual(got, want) || fmt.Sprint(err) != fmt.Sprint(wantErr) || status.Code(err) != status.Code(wantErr) {
			t.Errorf("%s got %+v %v, want %+v %v", name, got, err, want, wantErr)
		}
		t.Log("compared", name)
	}
	normal := func(name string) { check(name, arrayID, labVol) }
	normal("no-dir")
	openPopulate(root, 9)
	labMust(os.Symlink("../../other-1", target("aaaaaaaaaaaaaaaa", labVol)))
	normal("wrong-system")
	labMust(os.Symlink("../../missing", path))
	normal("dangling")
	labMust(os.Remove(path))
	labMust(os.Symlink(path, path))
	normal("loop")
	labMust(os.Remove(path))
	labMust(os.Symlink("../../other-1", path))
	normal("relative")
	labMust(os.Remove(path))
	labMust(os.Symlink(filepath.Join(root, "other-2"), path))
	normal("retarget")
	labMust(os.Remove(path))
	normal("deleted")
	labMust(os.WriteFile(path, nil, 0600))
	normal("regular")
	for _, v := range []string{"ABCDEF0123456789", "short", "a_b", "", ".*", "xyz-xyz", "0123456789abcde."} {
		labMust(os.Symlink(path, target(arrayID, v)))
		check("mixed-"+v, arrayID, v)
	}
	check("slash", arrayID, "../other-2")
	check("empty-system", "", labVol)
	check("wrong-case", "14DBBF5617523654", labVol)
}

func TestOpenPublish(t *testing.T) {
	labSetup()
	apiVersion = "4.0"
	inducedError = errors.New("")
	obs := &labObserver{}
	gateway := httptest.NewServer(obs.wrap(getHandler(), 0))
	defer gateway.Close()
	sys := &systemArray{ID: arrayID}
	sys.Init()
	systemArrays = map[string]*systemArray{gateway.Listener.Addr().String(): sys}
	admin, e := sio.NewClientWithArgs(gateway.URL, "4.0", 10, true, false, "")
	labMust(e)
	admin.SetToken("unit-fixture")
	admin.SetRequestObserver(obs)
	x := labNew(admin, t.TempDir(), "sdc", labPool)
	for _, k := range []string{"C", "A", "S"} {
		_, err := x.call(k)
		labMust(err)
	}
	x.expose(labVol)
	n, e := strconv.Atoi(os.Getenv("PF_N"))
	labMust(e)
	rounds, e := strconv.Atoi(os.Getenv("PF_ROUNDS"))
	labMust(e)
	openPopulate(x.dir, n)
	if os.Getenv("PF_INFO") == "1" {
		csmlog.SetLevel(csmlog.InfoLevel)
	}
	before := len(obs.snapshot())
	f, e := os.OpenFile(filepath.Join(os.Getenv("PF_OUT"), "samples.jsonl"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0600)
	labMust(e)
	defer f.Close()
	check := func() {
		m := gofsutil.GOFSMockMounts
		if len(m) != 1 || m[0].Device != x.dir+"/block" || m[0].Path != x.dir+"/target" {
			t.Fatalf("bad bind %+v", m)
		}
	}
	publish := func() int64 {
		gofsutil.GOFSMockMounts = nil
		if e := os.Remove(x.dir + "/target"); e != nil && !errors.Is(e, os.ErrNotExist) {
			t.Fatal(e)
		}
		start := time.Now()
		_, err := x.call("P")
		ns := time.Since(start).Nanoseconds()
		labMust(err)
		check()
		return ns
	}
	publish()
	times := make([]int64, rounds)
	runtime.GC()
	var a, b runtime.MemStats
	runtime.ReadMemStats(&a)
	for i := range times {
		times[i] = publish()
	}
	runtime.ReadMemStats(&b)
	_, e = x.call("P")
	labMust(e)
	check()
	if len(obs.snapshot()) != before {
		t.Fatal("unexpected HTTP")
	}
	_, e = fmt.Fprintln(f, string(labJSON(map[string]any{"tag": os.Getenv("PF_TAG"), "info": os.Getenv("PF_INFO"), "n": n, "times": times, "bytes": b.TotalAlloc - a.TotalAlloc, "allocs": b.Mallocs - a.Mallocs})))
	labMust(e)
}
