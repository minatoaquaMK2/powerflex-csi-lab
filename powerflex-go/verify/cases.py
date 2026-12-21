"""Precomputed schedules. The generated program cannot select its randomness."""
import itertools, json, random
from pathlib import Path
LEDGER=json.loads((Path(__file__).resolve().parents[1]/"contract/ledger.json").read_text())
MODES=LEDGER["profiles"]
PROTOS=["sdc","nvme"]

def case(p,ident,flags="",busy=0,lose="",us=1000):
    flags=flags.split() if isinstance(flags,str) else flags
    return dict(id=p+"/"+str(ident),p=p,flags=sorted(set(flags)),busy=busy,lose=lose,us=us)
def common(p):
    terms="install2 other gone noHost stamp self wrongpool wrongsize same warm noPool rejectCreate noReceipt rejectMap nodevice bindErr unusedFlag pool2 host2 ambiguousC ambiguousA installErr"
    if p=="nvme":terms+=" deleted unregistered empty connector portal2 duplicate listErr"
    else:terms+=" decoy lower"
    return [case(p,"normal")]+[case(p,x,x) for x in terms.split()]+[
        case(p,"loss",lose="CASP"),case(p,"compound","ambiguousC ambiguousA pool2 stamp host2",lose="CASP"),
        case(p,"bound","bound",lose="P")]
def train(p,mode):
    cases=common(p)
    if MODES[mode]["late"]:
        cases += [case(p,"exhaust",busy=101),case(p,"limit",busy=100),case(p,"recover",busy=2)]
    if MODES[mode]["churn"]:
        cases += [case(p,f,f) for f in ["repool","rehost","checkErr","publisherErr"]+(["rotate"] if p=="nvme" else [])]
    return cases
def challenges(p):
    xs=["reverseErr","rename","stale"]
    if p=="nvme":xs+=["lateHost","oldID"]
    return [case(p,"outside-"+x,x) for x in xs]
def seed(p,mode,n):
    # Seeds in a disjoint domain from search. All draws happen outside the Go executor.
    r=random.Random(700_000_003*n+1237*list(MODES).index(mode)+int(p=="nvme"))
    nv=p=="nvme";f=[]
    def coin(n):return r.randrange(n)==0
    def option(odds,options):
        if coin(odds):f.append(r.choice(options.split()))
    for t in ["stamp","pool2","install2","host2"]+(["portal2"] if nv else ["lower"]):
        if coin(2):f.append(t)
    for t in ["warm","duplicate" if nv else "decoy"]:
        if coin(4):f.append(t)
    option(6,"wrongsize wrongpool same same")
    if not set(f)&{"wrongsize","wrongpool","same"}:option(9,"ambiguousC")
    option(8,"noReceipt noPool installErr rejectCreate")
    if nv:option(10,"listErr")
    option(3,"self other gone noHost rejectMap ambiguousA")
    if nv:option(5,"empty deleted unregistered connector")
    option(5,"nodevice bound bindErr")
    if MODES[mode]["churn"]:
        option(10,"repool checkErr")
        if not set(f)&{"self","other","gone","noHost"}:option(3,"rehost rehost publisherErr")
        if nv:option(5,"rotate")
    lose="".join(k for k in "CASP" if coin(4))
    busy=r.choice([1,2,3,10,99,100,101,102]) if MODES[mode]["late"] and coin(6) else 0
    return case(p,f"{mode}-seed-{n}",f,busy,lose,r.randrange(50,5050))

def grid(p,mode):
    """Full product of a stated cut set; the large random suite varies other features."""
    nv=p=="nvme";churn=MODES[mode]["churn"]
    axes=[
        ["","repool"] if churn else [""],
        ["","self","other","gone","noHost"]+(["rehost"] if churn else []),
        ["","deleted","unregistered","empty","connector"]+(["rotate"] if churn else []) if nv else [""],
        ["","nodevice","bindErr","bound"],
        [0,101] if MODES[mode]["late"] else [0],
        ["","CASP"]]
    return [case(p,f"{mode}-grid-{j}"," ".join(vals[:4]),vals[4],vals[5],1250)
            for j,vals in enumerate(itertools.product(*axes))]
def validation(p,mode,n=2000,start=100000):
    return train(p,mode)+grid(p,mode)+[seed(p,mode,i) for i in range(start,start+n)]
def promotion(p):
    # Naked traffic misses a plate of legal failures. Keep these isolating cases for every round.
    return train(p,"churn")+challenges(p)
