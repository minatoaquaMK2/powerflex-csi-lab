"""A functional oracle computed from input facts. No Go code, mask, request counts or lower-bound table."""
import datetime, json
from .cases import MODES
SYSTEM="14dbbf5617523654"
VOLUME=SYSTEM+"-"+b"pf-lab01".hex()
MOUNT="$CASE/block->$CASE/target:bind"
FOREIGN="d0f055a70000000c"
def facts(c):
    f=set(c["flags"]);nv=c["p"]=="nvme"
    host="15d2cc7500010001" if "host2" in f else "15d2cc7400010000" if nv else "d0f055a700000000"
    if "rehost" in f:host="d0f055a70000000f"
    ip="10.0.1.11" if "portal2" in f else "10.0.1.10"
    dt=datetime.datetime.fromtimestamp(1542129719+13*("stamp" in f),datetime.timezone.utc)
    name="" if "reverseErr" in f else "Archive" if "rename" in f else "Gold"
    inst="" if "installErr" in f else "1c078b073d75512d" if "install2" in f else "1c078b073d75512c"
    v={"capacity_bytes":8*1024**3,"volume_id":VOLUME,"volume_context":{
        "StorageSystem":SYSTEM,"Name":"pf-lab01","fsType":"","StoragePoolName":name,
        "CreationTime":dt.strftime("%Y-%m-%d %H:%M:%S +0000 UTC"),
        "InstallationID":inst,"StoragePoolID":"e65f9c270000000"+str(int("pool2" in f))}}
    return f,nv,host,ip,{"volume":v}

def oracle(c):
    f,nv,host,ip,receipt=facts(c)
    existing=bool(f&{"wrongsize","wrongpool","same"})
    rows=[]
    creates=tries=maps=0
    owner=""
    def step(k,code="OK",local=None,mounted=False,reply=None,repeat=True):
        if code=="OK" and reply is None:reply={}
        r=dict(rpc=k,code=code,reply=reply,creates=creates,maps=maps,tries=tries,owner=owner)
        if local:r["local"]=local
        if mounted:r["mounts"]=[MOUNT]
        rows.append(r)
        if repeat and k in c["lose"] and code=="OK":rows.append(dict(r))
        return rows
    if "noPool" in f or ("rejectCreate" in f and not existing):return step("C","Internal")
    creates=int(not existing)
    if creates and "ambiguousC" in f:step("C","Internal")
    if f&{"noReceipt","checkErr"}:return step("C","Unavailable")
    if f&{"repool","wrongsize","wrongpool"}:return step("C","AlreadyExists")
    if c["busy"]>100:return step("C","Unknown",reply=receipt)
    step("C",reply=receipt)
    owner=host if "self" in f else FOREIGN if f&{"other","oldID"} else ""
    if f&{"noHost","gone"}:return step("A","NotFound")
    if "publisherErr" in f:return step("A","Internal" if nv else "NotFound")
    if owner==FOREIGN and not (nv and "oldID" in f):return step("A","FailedPrecondition")
    if not owner:
        tries=1
        if "rejectMap" in f:return step("A","Internal")
        maps=1;owner=host
        if "ambiguousA" in f:step("A","Internal")
    step("A")
    local=[]
    if nv:
        if "empty" in f:return step("S","Internal")
        local=["discover="+ip,"login="+ip]
        if f&{"deleted","unregistered"}:return step("S","NotFound",local)
        if "rotate" in f:return step("S","Internal",local)
        local+=["connect="+ip+":4420"]
        if "connector" in f:return step("S","Internal",local)
    step("S",local=local)
    if "stale" in f:owner=FOREIGN
    if "nodevice" in f:return step("P","NotFound" if nv else "InvalidArgument")
    if "bindErr" in f:return step("P","Internal")
    return step("P",mounted=True)

def effect(s):
    return {k:v for k,v in s.items() if k not in {"us","http","ops","error"}}
def plain(row):
    return [effect(s) for s in row["steps"]]
def firstdiff(expected,actual):
    if expected==actual:return None
    if isinstance(expected,dict) and isinstance(actual,dict):
        for k in sorted(expected.keys()|actual.keys()):
            if k not in expected or k not in actual:return (str(k),expected.get(k),actual.get(k))
            d=firstdiff(expected[k],actual[k])
            if d:return (str(k)+("."+d[0] if d[0] else ""),*d[1:])
    return ("",expected,actual)

def judge(c,row,mode,strict_owner=False):
    if row.get("id")!=c["id"]:raise AssertionError("case mismatch")
    if row.get("invalid"):return ["I3" if any(k in row["invalid"] for k in ["wrong-owner","blind-map"]) else "I7","backend",[],row["invalid"]]
    expected=oracle(c);actual=plain(row);f=set(c["flags"])
    if row["calls"]!=sum(len(s["ops"]) for s in row["steps"]):return ["I7","call reconciliation",True,False]
    for i,(ex,got) in enumerate(zip(expected,actual)):
        if ex!=got:
            loc,need,obs=firstdiff(ex,got);k=ex["rpc"]
            inv={"C":"I2" if ex["code"]=="Unknown" else "I1","A":"I3","S":"I4","P":"I5"}[k]
            return [inv,f"{k}[{i}].{loc}",need,obs]
    if len(expected)!=len(actual):return ["I6","attempts",len(expected),len(actual)]
    # Time is virtual. No sleeps are allowed to disappear from the retry boundary.
    busy=c["busy"]
    for i,s in enumerate(row["steps"]):
        ops=s["ops"]
        extra=0
        if s["rpc"]=="C" and s["reply"] is not None:
            late=[x for x in ops if x.startswith("C.tail")]
            if MODES[mode]["late"] or late:
                w=min(101,busy)
                want=["C.tail/503"]*w+([] if w==101 else ["C.tail"])
                if want!=late or ops[-len(want):]!=want:return ["I2","readability",f"{len(want)} final attempts",len(late)]
                extra+=min(100,w)*3000;busy-=w
        if s["rpc"]=="P" and "nodevice" in f and c["p"]=="sdc":extra+=30000000
        # Every simulated wire request advances by its preselected service time.
        if s["us"]!=len(ops)*c["us"]+extra:return ["I7","clock",len(ops)*c["us"]+extra,s["us"]]
        if strict_owner and s.get("mounts") and s["owner"]!=facts(c)[2]:return ["X1","owner",facts(c)[2],s["owner"]]
    return None

def counts(row):
    return [sum(len(s["ops"]) for s in row["steps"] if s["rpc"]==k) for k in "CASP"]
def semantic(row):
    # Includes retries, stage order, durable effects and all returned fields.
    return json.dumps(plain(row),sort_keys=True,separators=(",",":"))
