"""A finite Go edit grammar written by the coding agent. No harness edits.
Dynamic builds are for cheap search only. Each selected constant policy is
regenerated as an independent static diff and tested from the clean revision.
"""

import difflib
import json
import subprocess as sp

from runner.prepare import ROOT, run

KEYS = (
    "C.poolName",
    "C.check",
    "C.tail",
    "A.publisher",
    "C.install",
    "A.status",
    "A.byName",
    "S.connect",
    "S.exists",
    "S.registry",
)


def bit(k):
    return 1 << KEYS.index(k)


def names(mask):
    return [k for k in KEYS if mask & bit(k)]


def masks(protocol):
    return range(1 << (6 if protocol == "sdc" else len(KEYS)))


FILES = ("controller.go", "service.go", "publisher.go", "stager.go", "node.go", "nvme_utils.go")


def once(s, a, b):
    if s.count(a) != 1:
        raise ValueError(f"expected one anchor {a[:75]!r}, got {s.count(a)}")
    return s.replace(a, b)


def edit(src, mask=None):
    dyn = mask is None
    has = lambda k: dyn or bool(mask & bit(k))
    test = lambda k: ("labMask&" + str(bit(k)) + " != 0") if dyn else "true"
    use = lambda k, gate: ("(" + test(k) + ") && " if dyn else "") + gate
    info = json.loads((ROOT / "runner/source.json").read_text())
    orig = {}
    for n in FILES:
        path = src / "service" / n
        want = next(x["git_blob"] for x in info.values() if x["path"] == "service/" + n)
        if run("git", "hash-object", path, cwd=src, capture=True) != want:
            raise ValueError("source drift " + n)
        orig[n] = path.read_text()
    c, s, p, t, n, u = [orig[f] for f in FILES]
    if dyn:
        # A package variable exists only in the diagnostic search build.
        c += "\n// Search harness only; static output has no policy switch.\nvar labMask int\n"
    if any(has(k) for k in KEYS[:3]):
        a = "vi := s.getCSIVolume(vol, systemID)"
        intro = """// CreateVolume records the exact pool ID it resolved in volumeParam.
        // Keep the original path for duplicate creates and unconfirmed IDs.
        freshBlock := createResp != nil && pdID == "" && !zoneTopology &&
            accTypeIsBlock(req.GetVolumeCapabilities()) && volumeParam.StoragePoolID != "" &&
            volumeParam.StoragePoolID == vol.StoragePoolID
        """
        if has("C.poolName"):
            intro += (
                """
            // Assumes a canonical, unique pool name through receipt assembly.
            if """
                + use("C.poolName", "freshBlock")
                + """ && s.storagePoolIDToName[vol.StoragePoolID] == "" {
                s.storagePoolIDToName[vol.StoragePoolID] = storagePool
            }
            """
            )
        c = once(c, a, intro + a)
        if has("C.check"):
            a = "spID, err := s.getStoragePoolID(storagePool, systemID, pdID)"
            c = once(
                c,
                a,
                """// Valid only while the pool binding is stable for this RPC.
            spID := volumeParam.StoragePoolID
            if !("""
                + use("C.check", "freshBlock")
                + """) {
                spID,err = s.getStoragePoolID(storagePool,systemID,pdID)
            }""",
            )
        if has("C.tail"):
            a = "volumeID := getVolumeIDFromCsiVolumeID(vi.VolumeId)"
            c = once(
                c,
                a,
                """// The experimental contract treats the receipt read as sufficient.
            if """
                + use("C.tail", "freshBlock")
                + """ {
                return csiResp,nil
            }
            """
                + a,
            )
    if has("C.install"):
        a = "installationID, err := s.getArrayInstallationID(systemID)"
        j = s.index(a, s.index("func (s *service) getCSIVolume("))
        s = s[:j] + s[j:].replace(
            a,
            """var err error
        var installationID string
        if """
            + test("C.install")
            + """ {
            installationID=s.systems[systemID].System.InstallID
        } else {installationID,err=s.getArrayInstallationID(systemID)}""",
            1,
        )
    if has("A.publisher") or has("A.byName"):
        a = "_, hostType, err := s.getHostIDAndType(systemID, nodeID)"
        lhs = "hostID" if has("A.publisher") else "_"
        b = 'blockPublish := req.GetVolumeCapability().GetBlock() != nil && volumeContext[KeyFsType] != "nfs"\n'
        if has("A.byName"):
            b += (
                """resolve := s.getHostIDAndType
            if """
                + use("A.byName", "blockPublish")
                + """{resolve=s.resolveBlockHost}
            """
                + lhs
                + ",hostType,err:=resolve(systemID,nodeID)"
            )
            k = "func (s *service) getHostIDAndType("
            s = once(
                s,
                k,
                """// resolveBlockHost applies the SDK's ordered, case-sensitive filters
// to one host list. GUID matches have priority even if a name appears first.
// On a failed first read or a miss, keep the original name lookup and error.
func (s *service) resolveBlockHost(systemID, nodeID string) (string,string,error) {
    system:=s.systems[systemID]
    hosts,err:=system.GetSdc()
    if err==nil {
        guid:=strings.ToUpper(nodeID)
        for _,host:=range hosts {
            if host.SdcGUID==guid {
                if host.ID!="" {return host.ID,SDC,nil}
                break
            }
        }
        for _,host:=range hosts {
            if host.Name==nodeID {if host.ID!="" {return host.ID,NVMeTCP,nil}; break}
        }
    }
    nvme,err:=system.FindSdc("Name",nodeID)
    if err!=nil{return "","",err}
    return nvme.Sdc.ID,NVMeTCP,nil
}

"""
                + k,
            )
        else:
            b += lhs + ", hostType, err := s.getHostIDAndType(systemID, nodeID)"
        c = once(c, a, b)
    if has("A.publisher"):
        a = "var publisher VolumePublisher"
        c = once(
            c,
            a,
            """// Reuse only under RPC-stable host identity.
        if !("""
            + use("A.publisher", "blockPublish")
            + """) {hostID=""}
        """
            + a,
        )
        for typ in ["NVMePublisher", "SDCPublisher"]:
            a = "publisher = &" + typ + "{"
            c = once(c, a, a + "\nresolvedID: hostID,")
            a = "type " + typ + " struct {"
            p = once(p, a, a + "\nresolvedID string")
        start = p.index("nvmeHost, err := p.svc.systems[systemID].FindSdc")
        end = p.index("if len(p.vol.MappedSdcInfo)", start)
        p = (
            p[:start]
            + """hostID:=p.resolvedID
        if hostID=="" {
        """
            + p[start:end].rstrip()
            + "\n"
            + """hostID=nvmeHost.Sdc.ID
        }

        """
            + p[end:].replace("nvmeHost.Sdc.Name", "nodeID").replace("nvmeHost.Sdc.ID", "hostID")
        )
        start = p.index("sdcID, err := p.svc.getSDCID")
        end = p.index("if len(p.vol.MappedSdcInfo)", start)
        p = (
            p[:start]
            + """sdcID:=p.resolvedID
        if sdcID=="" {
        var err error
        """
            + p[start:end].replace("sdcID, err :=", "sdcID, err =").rstrip()
            + "\n"
            + """}

        """
            + p[end:]
        )
    if has("A.status"):
        a = "vol, err := s.getVolByID(volID, systemID)"
        j = c.index(a, c.index("func (s *service) ControllerPublishVolume("))
        c = c[:j] + c[j:].replace(
            a,
            """var vol *siotypes.Volume
        if """
            + test("A.status")
            + """ {
            vol=&siotypes.Volume{ID:volID}
        } else {vol,err=s.getVolByID(volID,systemID)}""",
            1,
        )
    if has("S.connect"):
        a = "func (s *service) discoverNVMeTargets(system *goscaleio.System) ([]gonvme.NVMeTarget, error) {"
        u = once(
            u,
            a,
            a
            + """
            targets,_,err:=s.discoverNVMeSnapshot(system)
            return targets,err
        }

        // Keep the ordered portal input alongside the discovered targets for this Stage only.
        func (s *service) discoverNVMeSnapshot(system *goscaleio.System) ([]gonvme.NVMeTarget, []string, error) {""",
        )
        u = once(
            u,
            'return nil, fmt.Errorf("failed to get targets from array: %w", err)',
            'return nil,nil, fmt.Errorf("failed to get targets from array: %w", err)',
        )
        u = once(u, "return targets, err", "return targets,portals,err")
        a = "func (s *service) discoverAndConnectNVMeTargets(system *goscaleio.System) error {"
        j = u.index(a)
        k = u.index("\n}", j)
        u = (
            u[:j]
            + a
            + """
            _,err:=s.connectNVMeSnapshot(system)
            return err
        }

        func (s *service) connectNVMeSnapshot(system *goscaleio.System) ([]string,error){
            targets,portals,err:=s.discoverNVMeSnapshot(system)
            if err!=nil{return nil,err}
            return portals,s.connectToNVMeTargets(system,targets)"""
            + u[k:]
        )
        a = "if err := s.discoverAndConnectNVMeTargets(s.systems[systemID]); err != nil {"
        n = once(
            n,
            a,
            """portals,err:=s.connectNVMeSnapshot(s.systems[systemID])
        if err!=nil {""",
        )
        a = "targetNqnCopy := s.getNVMeTargetNqnSnapshot()"
        n = once(
            n,
            a,
            """// Require a stable SDT list through block staging.
        if !("""
            + use("S.connect", "req.GetVolumeCapability().GetBlock()!=nil")
            + """){portals=nil}
        """
            + a,
        )
        a = "targetNqn:     targetNqnCopy,"
        n = once(n, a, "portals:portals,\n" + a)
        t = once(t, "type NVMeStager struct {", "type NVMeStager struct {\nportals []string")
        j = t.index("targetPortals, err := getNVMETCPTargetsInfoFromStorage(system)")
        k = t.index("nvmeTargets := buildNVMeTargetInfo", j)
        t = (
            t[:j]
            + """targetPortals:=n.portals
        if targetPortals==nil {
        """
            + t[j:k].replace("targetPortals, err :=", "targetPortals, err =").rstrip()
            + "\n"
            + """}

        """
            + t[k:]
        )
    if has("S.exists"):
        j = t.index("_, err = n.adminClient.GetVolume(")
        k = t.index("// Build NGUID", j)
        t = t[:j] + "if !(" + test("S.exists") + ") {\n" + t[j:k] + "}\n\n" + t[k:]
    if has("S.registry"):
        a = "type NVMeStager struct {"
        t = once(t, a, a + "\nprobed *goscaleio.System")
        a = "targetNqn:     targetNqnCopy,"
        n = once(n, a, "probed:s.systems[systemID],\n" + a)
        a = 'system, err := n.adminClient.FindSystem(n.systemID, "", "")'
        t = once(
            t,
            a,
            """system:=n.probed
        if !("""
            + test("S.registry")
            + """) || system==nil {
            system,err=n.adminClient.FindSystem(n.systemID,"","")
        }""",
        )
    diffs = []
    for fn, new in zip(FILES, [c, s, p, t, n, u]):
        before = orig[fn]
        if new == before:
            continue
        # Avoid unrelated normalization of the upstream import ordering.
        if not dyn:
            new = (
                new.replace("if !(blockPublish)", "if !blockPublish")
                .replace("if !(freshBlock)", "if !freshBlock")
                .replace(
                    "if !(req.GetVolumeCapability().GetBlock()!=nil)",
                    "if req.GetVolumeCapability().GetBlock()==nil",
                )
            )
        formatted = sp.check_output(["gofmt"], input=new, text=True)
        after = before.split("\n)\n", 1)[0] + "\n)\n" + formatted.split("\n)\n", 1)[1]
        diffs.extend(
            difflib.unified_diff(
                before.splitlines(True),
                after.splitlines(True),
                "a/service/" + fn,
                "b/service/" + fn,
                n=3,
            )
        )
    diff = "".join(diffs)
    if not dyn and "labMask" in diff:
        raise ValueError("dynamic search switch leaked")
    return diff
