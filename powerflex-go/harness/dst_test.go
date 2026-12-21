//go:build pfdst

// Real driver + SDK. Only the HTTP transport, local device view and clock are simulated.
package service

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/dell/gofsutil"
	"github.com/dell/gonvme"
	sio "github.com/dell/goscaleio"
	"google.golang.org/grpc/status"
)

type labCase struct {
	ID       string   `json:"id"`
	Protocol string   `json:"p"`
	Flags    []string `json:"flags"`
	Lose     string   `json:"lose"`
	Busy     int      `json:"busy"`
	RTT      int      `json:"us"`
}

func (w labCase) has(s string) bool { return slices.Contains(w.Flags, s) }

type labScenarioSet struct {
	Masks []int     `json:"masks"`
	Cases []labCase `json:"cases"`
	Keep  bool      `json:"keep"`
}
type labAttempt struct {
	RPC     string   `json:"rpc"`
	Code    string   `json:"code"`
	Reply   any      `json:"reply"`
	Creates int      `json:"creates"`
	Tries   int      `json:"tries"`
	Maps    int      `json:"maps"`
	Owner   string   `json:"owner"`
	Mounts  []string `json:"mounts,omitempty"`
	Local   []string `json:"local,omitempty"`
	Ops     []string `json:"ops"`
	// Only retain bodies in diagnostic mode. Every POST is validated online.
	HTTP  []labHTTP `json:"http,omitempty"`
	Error string    `json:"error,omitempty"`
	US    int64     `json:"us"`
}
type labRow struct {
	ID      string       `json:"id"`
	Mask    int          `json:"mask"`
	Steps   []labAttempt `json:"steps"`
	Calls   int          `json:"calls"`
	Invalid []string     `json:"invalid,omitempty"`
}
type labGateway struct {
	labCase
	client                                                      *labClient
	row                                                         labRow
	obs                                                         labObserver
	pool, install, host, node, portal                           string
	created, bound, volumeSeen, hostSeen, sdtsSeen, installSeen bool
	stage                                                       string
	creates, tries, maps, late                                  int
	owner                                                       string
	ops, local                                                  []string
	replayCommit, replayMap                                     bool
}

const (
	poolTwo     = "e65f9c2700000001"
	replacement = "e65f9c2700000002"
	hostTwo     = "15d2cc7500010001"
	newHost     = "d0f055a70000000f"
	ownerOther  = "d0f055a70000000c"
	installTwo  = "1c078b073d75512d"
	initialIP   = "10.0.1.10"
	otherIP     = "10.0.1.11"
	nextIP      = "10.0.1.12"
)

func (g *labGateway) bad(s string) { g.row.Invalid = append(g.row.Invalid, s) }
func (g *labGateway) init(x *labClient) {
	g.client = x
	g.created = g.has("same") || g.has("wrongsize") || g.has("wrongpool")
	g.pool = labPoolID
	g.install = labInstall
	g.portal = initialIP
	g.host = labSDC
	if g.Protocol == "nvme" {
		g.host = goodSdcIDNVMe
	}
	if g.has("pool2") {
		g.pool = poolTwo
	}
	if g.has("install2") {
		g.install = installTwo
	}
	if g.has("host2") {
		g.host = hostTwo
	}
	if g.has("portal2") {
		g.portal = otherIP
	}
	if g.has("lower") {
		x.host = strings.ToLower(x.host)
	}
	g.node = x.host
	g.late = g.Busy
	x.svc.systems[arrayID].System.InstallID = labInstall
	if g.has("warm") {
		x.svc.storagePoolIDToName[g.pool] = "Gold"
	}
	x.connector.fail = g.has("connector")
	x.svc.nvmeLib = labNVMe{x.svc.nvmeLib, g}
}

type labNVMe struct {
	gonvme.NVMEinterface
	g *labGateway
}

func (m labNVMe) DiscoverNVMeTCPTargets(address string, login bool) ([]gonvme.NVMeTarget, error) {
	m.g.local = append(m.g.local, "discover="+address)
	return m.NVMEinterface.DiscoverNVMeTCPTargets(address, login)
}
func (m labNVMe) NVMeTCPConnect(t gonvme.NVMeTarget, login bool) error {
	m.g.local = append(m.g.local, "login="+t.Portal)
	return m.NVMEinterface.NVMeTCPConnect(t, login)
}

type labObj = map[string]any

func labResp(code int, v any) (int, any) { return code, v }
func labFail(code int, msg string) (int, any) {
	return code, labObj{"message": msg, "httpStatusCode": code, "errorCode": 6}
}
func (g *labGateway) op(s string) { g.ops = append(g.ops, g.stage+"."+s) }
func (g *labGateway) request(r *http.Request) (int, any) {
	path := r.URL.Path
	method := r.Method
	volPath := "/api/instances/Volume::" + labVol
	if r.Method == "POST" {
		var args labObj
		labMust(json.NewDecoder(r.Body).Decode(&args))
		switch path {
		case "/api/types/Volume/instances":
			g.op("commit")
			want := labObj{"protectionDomainId": arrayID, "storagePoolId": g.pool, "volumeType": "ThinProvisioned", "volumeSizeInKb": "8388608", "name": labName}
			if !bytes.Equal(labJSON(args), labJSON(want)) || g.stage != "C" {
				g.bad("create-body")
			}
			if g.created {
				return labFail(500, sioGatewayVolumeNameInUse)
			}
			if g.has("rejectCreate") {
				return labFail(503, "create rejected")
			}
			g.created = true
			g.creates++
			if g.has("ambiguousC") && !g.replayCommit {
				g.replayCommit = true
				return labFail(503, "lost create acknowledgement")
			}
			return labResp(200, labObj{"id": labVol})
		case "/api/types/Volume/instances/action/queryIdByKey":
			g.op("lookup")
			if args["name"] != labName || !g.created {
				g.bad("lookup-key")
			}
			return labResp(200, labVol)
		case volPath + "/action/addMappedHost", volPath + "/action/addMappedSdc":
			g.op("map")
			g.tries++
			suffix, key := "Sdc", "sdcId"
			if g.Protocol == "nvme" {
				suffix, key = "Host", "hostId"
			}
			if path != volPath+"/action/addMapped"+suffix || len(args) != 2 || args["allowMultipleMappings"] != "false" || g.stage != "A" {
				g.bad("map-mode")
			}
			id, _ := args[key].(string)
			if id != g.host {
				g.bad("wrong-owner")
			}
			if g.owner != "" || !g.created {
				g.bad("blind-map")
				return labFail(409, "map conflict")
			}
			if g.has("rejectMap") {
				return labFail(503, "map rejected")
			}
			g.maps++
			g.owner = id
			if g.has("ambiguousA") && !g.replayMap {
				g.replayMap = true
				return labFail(503, "lost map acknowledgement")
			}
			return labResp(200, nil)
		}
	}
	if method != "GET" {
		g.bad("unexpected:" + method + path)
		return labFail(404, "invalid path")
	}
	switch path {
	case "/api/types/StoragePool/instances":
		name, id := "Gold", g.pool
		if !g.volumeSeen {
			g.op("resolve")
			if g.has("noPool") {
				return labResp(200, []labObj{})
			}
		} else if !g.installSeen {
			g.op("poolName")
			if g.has("reverseErr") {
				return labFail(503, "reverse unavailable")
			}
			if g.has("rename") {
				name = "Archive"
			}
		} else {
			g.op("check")
			if g.has("repool") {
				id = replacement
			}
			if g.has("checkErr") {
				return labFail(503, "verification unavailable")
			}
		}
		return labResp(200, []labObj{{"id": id, "name": name, "protectionDomainId": arrayID}, {"id": "bbbbbbbbbbbbbbbb", "name": "Old", "protectionDomainId": arrayID}})
	case "/api/types/System/instances":
		if g.stage == "C" {
			g.op("install")
			g.installSeen = true
			if g.has("installErr") {
				return labFail(503, "installation unavailable")
			}
		} else {
			g.op("registry")
			if g.has("unregistered") {
				return labResp(200, []labObj{})
			}
		}
		return labResp(200, []labObj{{"id": arrayID, "name": "array-a", "installId": g.install}})
	case "/api/instances/System::" + arrayID + "/relationships/Sdc":
		if g.volumeSeen {
			g.op("publisher")
		} else if g.hostSeen {
			g.op("byName")
		} else {
			g.op("guid")
		}
		first := !g.hostSeen
		g.hostSeen = true
		if first && g.has("listErr") {
			return labFail(503, "transient host list failure")
		}
		if g.has("noHost") || (first && g.has("lateHost")) {
			return labResp(200, []labObj{})
		}
		if g.volumeSeen && g.has("publisherErr") {
			return labFail(503, "host changed")
		}
		var hosts []labObj
		if g.has("decoy") {
			hosts = append(hosts, labObj{"id": ownerOther, "name": g.node, "sdcGuid": "NO-MATCH"})
		}
		if g.Protocol == "nvme" {
			hosts = append(hosts, labObj{"id": g.host, "name": g.node, "hostType": "NVMeHost", "sdcGuid": "UNRELATED"})
		} else {
			hosts = append(hosts, labObj{"id": g.host, "name": "sdc01", "hostType": "SdcHost", "sdcGuid": goodNodeID})
		}
		if g.has("duplicate") {
			hosts = append(hosts, labObj{"id": ownerOther, "name": g.node, "sdcGuid": "ANOTHER"})
		}
		return labResp(200, hosts)
	case "/api/types/Sdt/instances":
		ip := g.portal
		if !g.sdtsSeen {
			g.op("discovery")
			g.sdtsSeen = true
		} else {
			g.op("connect")
			if g.has("rotate") {
				ip = nextIP
			}
		}
		if g.has("empty") {
			return labResp(200, []labObj{})
		}
		return labResp(200, []labObj{{"id": "a1", "ipList": []labObj{{"ip": ip, "role": "StorageAndHost"}}}})
	case volPath:
		switch g.stage {
		case "C":
			if g.volumeSeen {
				g.op("tail")
				if g.late > 0 {
					g.late--
					return labFail(503, "volume not readable")
				}
			} else {
				g.op("receipt")
				if g.has("noReceipt") {
					return labFail(503, "missing receipt")
				}
			}
		case "A":
			g.op("status")
			if g.has("gone") {
				return labFail(404, sioGatewayVolumeNotFound)
			}
		case "S":
			g.op("exists")
			if g.has("deleted") {
				return labFail(404, sioGatewayVolumeNotFound)
			}
		case "P":
			g.op("owner")
		}
		if !g.created {
			g.bad("read-before-create")
			return labFail(404, sioGatewayVolumeNotFound)
		}
		g.volumeSeen = true
		stamp := 1542129719
		if g.has("stamp") {
			stamp += 13
		}
		size := labSize / 1024
		if g.has("wrongsize") {
			size *= 2
		}
		id := g.pool
		if g.has("wrongpool") {
			id = "bbbbbbbbbbbbbbbb"
		}
		maps := []labObj{}
		if g.owner != "" {
			nm := "another"
			if g.owner == g.host || g.has("oldID") {
				nm = g.node
			}
			maps = append(maps, labObj{"sdcId": g.owner, "sdcName": nm})
		}
		if g.stage == "A" && g.has("rehost") && g.owner == "" {
			g.host = newHost
		}
		return labResp(200, labObj{"id": labVol, "name": labName, "creationTime": stamp, "storagePoolId": id, "sizeInKb": size, "mappedSdcInfo": maps})
	}
	g.bad("unexpected:" + method + path)
	return labFail(404, "invalid path")
}

// The same handler can run through net/http or the virtual transport.
func (g *labGateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	code, body := g.request(r)
	if code >= 400 {
		g.ops[len(g.ops)-1] += fmt.Sprintf("/%d", code)
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	if body != nil {
		_, _ = w.Write(labJSON(body))
	}
}

type labTransport struct{ h http.Handler }

func (tr labTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	rr := httptest.NewRecorder()
	if req.Body != nil {
		defer req.Body.Close()
	}
	tr.h.ServeHTTP(rr, req)
	res := rr.Result()
	res.Request = req
	return res, nil
}
func (g *labGateway) attempt(stage string, keep bool) bool {
	g.stage = stage
	g.volumeSeen = false
	g.hostSeen = false
	g.sdtsSeen = false
	g.installSeen = false
	g.ops = []string{}
	g.local = nil
	x := g.client
	if stage == "P" && g.has("stale") {
		g.owner = ownerOther
	}
	pos := len(g.obs.wire)
	cn := len(x.connector.volumes)
	start := time.Now()
	r, err := x.call(stage)
	elapsed := time.Since(start).Microseconds()
	for _, v := range x.connector.volumes[cn:] {
		for _, q := range v.Targets {
			g.local = append(g.local, "connect="+q.Portal)
			if q.Target != "nqn.1988-11.com.dell.mock:e6e2d5b871f1403E169D00000" || v.WWN != labVol+"64b94e5617523654" {
				g.bad("wrong-nguid-or-nqn")
			}
		}
	}
	s := labAttempt{RPC: stage, Code: status.Code(err).String(), Reply: r, Creates: g.creates, Maps: g.maps, Tries: g.tries,
		Owner: g.owner, Ops: g.ops, Local: g.local, US: elapsed}
	for _, m := range gofsutil.GOFSMockMounts {
		s.Mounts = append(s.Mounts, strings.ReplaceAll(m.Device+"->"+m.Path+":"+strings.Join(m.Opts, ","), x.dir, "$CASE"))
	}
	if keep {
		s.HTTP = g.obs.snapshot()[pos:]
		if err != nil {
			s.Error = strings.ReplaceAll(err.Error(), x.dir, "$CASE")
		}
	}
	if len(g.obs.wire)-pos != len(g.ops) {
		g.bad("unclassified-http")
	}
	g.row.Steps = append(g.row.Steps, s)
	return err == nil
}
func (g *labGateway) drive(keep bool) {
	for _, stage := range []string{"C", "A", "S", "P"} {
		if stage == "A" {
			if g.has("self") {
				g.owner = g.host
			}
			if g.has("other") || g.has("oldID") {
				g.owner = ownerOther
			}
		}
		if stage == "P" {
			if !g.has("nodevice") && g.owner != "" {
				g.client.expose(labVol)
			}
			if g.has("bound") {
				gofsutil.GOFSMockMounts = []gofsutil.Info{{Device: filepath.Join(g.client.dir, "block"), Path: filepath.Join(g.client.dir, "target"), Opts: []string{"bind"}}}
			}
		}
		success := g.attempt(stage, keep)
		if !success && ((stage == "C" && g.replayCommit) || (stage == "A" && g.replayMap)) {
			success = g.attempt(stage, keep)
		}
		if success && strings.Contains(g.Lose, stage) {
			success = g.attempt(stage, keep)
		}
		if !success {
			break
		}
	}
	g.row.Calls = len(g.obs.snapshot())
}
func labSim(sc labCase, mask int, root string, keep bool) labRow {
	labChoose(mask)
	g := &labGateway{labCase: sc, row: labRow{ID: sc.ID, Mask: mask}}
	admin, e := sio.NewClientWithArgs("http://pf.invalid", "4.0", 0, true, false, "")
	labMust(e)
	admin.SetToken("unit-fixture")
	admin.SetRequestObserver(&g.obs)
	admin.LabTransport(labTransport{g.obs.wrap(g, time.Duration(sc.RTT)*time.Microsecond)})
	dir, e := os.MkdirTemp(root, "trace")
	labMust(e)
	defer os.RemoveAll(dir)
	x := labNew(admin, dir, sc.Protocol, "Gold")
	g.init(x)
	gofsutil.GOFSMock.InduceBindMountError = sc.has("unusedFlag")
	gofsutil.GOFSMock.InduceMountError = sc.has("bindErr")
	gofsutil.GOFSMock.InduceWWNToDevicePathError = sc.has("nodevice")
	g.drive(keep)
	return g.row
}
func TestPFDST(t *testing.T) {
	labSetup()
	b, e := os.ReadFile(filepath.Join(os.Getenv("PF_IN"), "plan.json"))
	labMust(e)
	var plan labScenarioSet
	labMust(json.Unmarshal(b, &plan))
	f := labFile("dst.jsonl")
	defer f.Close()
	buf := bytes.NewBuffer(nil)
	enc := json.NewEncoder(buf)
	root := t.TempDir()
	total := 0
	synctest.Test(t, func(t *testing.T) {
		for _, mask := range plan.Masks {
			for _, sc := range plan.Cases {
				obs := labSim(sc, mask, root, plan.Keep)
				labMust(enc.Encode(obs))
				if buf.Len() > 524288 {
					_, e := io.Copy(f, buf)
					labMust(e)
				}
				total++
			}
		}
	})
	_, e = io.Copy(f, buf)
	labMust(e)
	t.Logf("rows=%d", total)
}
