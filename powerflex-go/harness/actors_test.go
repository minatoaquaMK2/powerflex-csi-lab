//go:build pfdst && pfactors

package service

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"testing"
	"testing/synctest"

	"github.com/container-storage-interface/spec/lib/go/csi"
	sio "github.com/dell/goscaleio"
	"google.golang.org/grpc/status"
)

// Two independent ControllerPublishVolume calls. The server schedules only the
// two events that can observe or change the current owner. A slot for an
// unnecessary write is consumed by the already-completed RPC instead.
type actorAnswer struct {
	code int
	data any
}
type actorEvent struct {
	op, result string
	reply      chan actorAnswer
}
type actorIO struct {
	events     chan actorEvent
	ids, nodes [2]string
	nv         bool
	target     int
}
type actorStory struct {
	Protocol  string    `json:"protocol"`
	Order     string    `json:"order"`
	Same      bool      `json:"same"`
	Ambiguous bool      `json:"ambiguous"`
	Weak      bool      `json:"weak"`
	History   []string  `json:"events"`
	First     [2]string `json:"first"`
	Retry     [2]string `json:"retry"`
	Tries     int       `json:"tries"`
	Writes    int       `json:"writes"`
	Owner     int       `json:"owner"`
	Calls     [2]int    `json:"calls"`
}

func (a *actorIO) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	path := r.URL.Path
	prefix := "/api/instances/Volume::" + labVol
	w.Header().Set("Content-Type", "application/json")
	if path == "/api/instances/System::"+arrayID+"/relationships/Sdc" && r.Method == "GET" {
		var list []labObj
		for i, id := range a.ids {
			host := labObj{"id": id, "sdcGuid": a.nodes[i], "name": fmt.Sprintf("sdc-%d", i)}
			if a.nv {
				host = labObj{"id": id, "name": a.nodes[i], "sdcGuid": "UNRELATED"}
			}
			list = append(list, host)
		}
		_, _ = w.Write(labJSON(list))
		return
	}
	ev := actorEvent{op: "read", reply: make(chan actorAnswer)}
	if r.Method == "POST" {
		key, suffix := "sdcId", "Sdc"
		if a.nv {
			key, suffix = "hostId", "Host"
		}
		var body labObj
		labMust(json.NewDecoder(r.Body).Decode(&body))
		if path != prefix+"/action/addMapped"+suffix || body[key] != a.ids[a.target] || body["allowMultipleMappings"] != "false" {
			panic("incorrect conditional mapping parameters")
		}
		ev.op = "write"
	} else if path != prefix || r.Method != "GET" {
		panic("unexpected path " + path)
	}
	a.events <- ev
	response := <-ev.reply
	w.WriteHeader(response.code)
	if response.data != nil {
		_, _ = w.Write(labJSON(response.data))
	}
}
func (a *actorIO) read(owner int) actorAnswer {
	maps := []labObj{}
	if owner >= 0 {
		maps = append(maps, labObj{"sdcId": a.ids[owner], "sdcName": a.nodes[owner]})
	}
	return actorAnswer{200, labObj{"name": labName, "id": labVol, "storagePoolId": labPoolID, "sizeInKb": labSize / 1024, "mappedSdcInfo": maps}}
}
func actorSim(t *testing.T, story actorStory) actorStory {
	story.Owner = -1
	clients := [2]*labClient{}
	io := [2]*actorIO{}
	observers := [2]labObserver{}
	for i := 0; i < 2; i++ {
		a := &actorIO{events: make(chan actorEvent, 1), ids: [2]string{labSDC, "d0f055aa00000001"},
			nodes: [2]string{goodNodeID, altNodeID}, nv: story.Protocol == "nvme", target: i}
		if a.nv {
			a.ids = [2]string{goodSdcIDNVMe, altSdcIDNVMe}
			a.nodes = [2]string{goodNodeIDNVMe, altNodeIDNVMe}
		}
		if story.Same {
			a.target = 0
		}
		io[i] = a
		admin, e := sio.NewClientWithArgs("http://pf.invalid", "4.0", 0, true, false, "")
		labMust(e)
		admin.SetToken("unit-fixture")
		admin.SetRequestObserver(&observers[i])
		admin.LabTransport(labTransport{observers[i].wrap(a, 0)})
		x := labNew(admin, t.TempDir(), story.Protocol, "Gold")
		x.host = a.nodes[a.target]
		x.vol = &csi.Volume{VolumeId: arrayID + "-" + labVol, CapacityBytes: labSize, VolumeContext: map[string]string{"Name": labName, KeyFsType: ""}}
		clients[i] = x
	}
	start := func(i int) {
		go func() {
			_, err := clients[i].call("A")
			io[i].events <- actorEvent{op: "return", result: status.Code(err).String()}
		}()
	}
	start(0)
	start(1)
	for pos, ch := range story.Order {
		i := int(ch - '0')
		a := io[i]
		ev := <-a.events
		story.History = append(story.History, fmt.Sprintf("%d.%s", i, ev.op))
		if !strings.ContainsRune(story.Order[:pos], ch) && ev.op != "read" {
			panic("no read")
		}
		switch ev.op {
		case "read":
			ev.reply <- a.read(story.Owner)
		case "return":
			story.First[i] = ev.result
		case "write":
			story.Tries++
			ans := actorAnswer{200, nil}
			if story.Owner >= 0 && !story.Weak {
				ans.code, ans.data = labFail(409, "conditional write conflict")
			} else {
				story.Owner = a.target
				story.Writes++
				if story.Ambiguous && story.Writes == 1 {
					ans.code, ans.data = labFail(503, "committed but response unavailable")
				}
			}
			ev.reply <- ans
		}
	}
	for i := 0; i < 2; i++ {
		if story.First[i] == "" {
			ev := <-io[i].events
			if ev.op != "return" {
				panic("unexpected second operation")
			}
			story.First[i] = ev.result
		}
	}
	// The retries observe the durable state only; attempts to remap are failures.
	for i := 0; i < 2; i++ {
		start(i)
		ev := <-io[i].events
		if ev.op != "read" {
			panic("retry skipped read")
		}
		ev.reply <- io[i].read(story.Owner)
		ev = <-io[i].events
		if ev.op != "return" {
			panic("retry attempted new write")
		}
		story.Retry[i] = ev.result
		story.Calls[i] = len(observers[i].snapshot())
	}
	return story
}
func TestPFActors(t *testing.T) {
	labSetup()
	f := labFile("actors.jsonl")
	defer f.Close()
	synctest.Test(t, func(t *testing.T) {
		for _, p := range []string{"sdc", "nvme"} {
			for _, order := range []string{"0011", "0101", "0110", "1001", "1010", "1100"} {
				for _, same := range []bool{false, true} {
					for _, lost := range []bool{false, true} {
						for _, weak := range []bool{false, true} {
							s := actorSim(t, actorStory{Protocol: p, Order: order, Same: same, Ambiguous: lost, Weak: weak})
							fmt.Fprintln(f, string(labJSON(s)))
						}
					}
				}
			}
		}
	})
}
