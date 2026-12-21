"""A bounded decision problem for a fresh raw-block chain.
No access to trace sizes, source.py, or the replay implementation.
Python 3.10+. Only logically distinct observations for this restricted API.
"""
from dataclasses import dataclass,asdict,replace
from itertools import product
import csv,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
RESULT=ROOT/'results'
@dataclass(frozen=True)
class Rules:
    gate:bool=False             # additional successful read after receipt assembled
    registry_epoch:bool=False   # system seen at C remains registered through S
    trusted_system:bool=False   # pre-probed controller & node state is authoritative
    exclusive:bool=False        # no deletion/remap/replay until first A
    no_delete:bool=False        # successful A pins volume through S
PROFILES={'guarded':Rules(),'late_gate':Rules(gate=True),
          'registry_epoch':Rules(registry_epoch=True),
          'trusted_system':Rules(trusted_system=True),
          'exclusive_C_A':Rules(exclusive=True),
          'pin_A_S':Rules(no_delete=True),
          'both_leases':Rules(exclusive=True,no_delete=True),
          'trusted_plus_leases':Rules(trusted_system=True,exclusive=True,no_delete=True)}
PROTOCOLS=('SDC','NVMe')
@dataclass(frozen=True)
class World:
    pool:str='p'
    stamp:int=10
    install:str='i'
    late:bool=True
    host:str='h'
    mapped:str='free'
    exists:bool=True
    registered:bool=True
    portal:str='a'
    local:str='ready'
def worlds(proto,r):
    nv=proto=='NVMe'
    def choose(test,*xs):return xs if test else xs[:1]
    for args in product(('p','q'),(10,11),choose(not r.trusted_system,'i','j'),
            choose(r.gate,True,False),('h','k'),
            choose(not r.exclusive,'free','self','other','gone'),
            choose(nv and not r.no_delete,True,False),
            choose(nv and not (r.trusted_system or r.registry_epoch),True,False),
            choose(nv,'a','b'),('ready','lost','bound')):
        yield World(*args)

# Timed observations. Same-operation repetitions can add no information inside
# an epoch. Pool list after POST cannot change the earlier request body.
# The host and target lists can be filtered locally. C has no information
# about future independent A or S changes. No future responses flow backwards.
READS={'C.pool':0,'C.detail':1,'C.system':1,'C.tail':2,'A.hosts':3,
       'A.detail':3,'S.targets':4,'S.detail':4,'S.system':4}
# Separate side effects. A successful new chain must transition from an
# empty object set to both predicates. No observation can create either.
EFFECTS={'C.create':frozenset({'created'}),'A.map':frozenset({'mapped'})}
def observations(w):
    detail=('v',w.pool,8,w.stamp)
    return {'C.pool':w.pool,'C.detail':detail+('free',),'C.system':w.install,
            'C.tail':detail+('free',) if w.late else None,
            'A.hosts':w.host,'A.detail':detail+(w.mapped,) if w.mapped!='gone' else None,
            'S.targets':w.portal,'S.detail':detail+('self',) if w.exists else None,
            'S.system':w.install if w.registered else None}
def decisions(w,proto,r):
    # A decision is observable at its own deadline. An error stops that chain.
    yield 0,('create',w.pool)
    yield 1,('receipt','v',w.pool,8,w.stamp,w.install)
    if r.gate:
        yield 2,('readable',w.late)
        if not w.late:return
    yield 3,{'free':('map',w.host),'self':('already',),
            'other':('FailedPrecondition',),'gone':('NotFound',)}[w.mapped]
    if w.mapped in ('other','gone'):return
    if proto=='NVMe':
        if not (w.exists and w.registered):
            yield 4,('NotFound',)
            return
        yield 4,('stage',w.portal)
    else:yield 4,('noop',)
    yield 5,{'ready':('bind',),'lost':('no-device',),'bound':('already',)}[w.local]
def free(w,deadline):
    # Local Linux observation is required, but charged zero in gateway units.
    return (w.local,) if deadline>=5 else ()
def subsets(keys):
    from itertools import combinations
    for n in range(len(keys)+1):
        yield from combinations(keys,n)
def delta(w):
    return {k:v for k,v in asdict(w).items() if getattr(World(),k)!=v}
def solve(proto,r):
    # Reads with no difference in any eligible world are harmless to include.
    keys=[k for k in READS if (proto=='NVMe' or not k.startswith('S.'))
          and (k!='C.tail' or r.gate)]
    base=World()
    normal=dict(decisions(base,proto,r))
    ref=observations(base)
    witnesses={}
    histories=list(worlds(proto,r))
    for w in histories:
        obs=observations(w)
        for t,out in decisions(w,proto,r):
            if out==normal[t]:continue
            if free(w,t)!=free(base,t):break
            diff=tuple(k for k in keys if READS[k]<=t and ref[k]!=obs[k])
            assert diff,('model cannot be realized',w,t)
            sample=dict(change=delta(w),deadline=t,normal=normal[t],alternative=out,distinguish=diff)
            if diff not in witnesses or len(sample['change'])<len(witnesses[diff]['change']):
                witnesses[diff]=sample
            break
    minimal=[s for s in witnesses if not any(set(a)<set(s) for a in witnesses)]
    # All adaptive policies must also distinguish each pair on the normal
    # path by its first differing decision. Find the smallest hitting sets.
    considered=list(subsets(keys))
    possible=[s for s in considered if all(set(s).intersection(d) for d in minimal)]
    best=possible[0]
    ties=[s for s in possible if len(s)==len(best)]
    # Independent upper bound: construct a uniform decision table for ALL
    # histories, at ALL reached deadlines. Never query beyond the deadline.
    table={}
    for w in histories:
        obs=observations(w)
        for t,goal in decisions(w,proto,r):
            view=(t,free(w,t),tuple((k,obs[k]) for k in best if READS[k]<=t))
            assert table.setdefault(view,goal)==goal,('ambiguous policy',w,view,goal)
    must={'created','mapped'}
    writes=next(s for s in subsets(list(EFFECTS)) if set().union(*(EFFECTS[k] for k in s))>=must)
    vector=[sum(k.startswith(rpc+'.') for k in best+writes) for rpc in 'CASP']
    return dict(protocol=proto,assumptions=asdict(r),worlds=len(histories),view_entries=len(table),
                candidates=keys,subsets_checked=len(considered),cheaper_rejected=sum(len(s)<len(best) for s in considered),
                certificates=[witnesses[s] for s in minimal],optima=ties,reads=best,writes=writes,
                by_rpc=vector,total=sum(vector))
def run():
    cert={};summary=[]
    for name,r in PROFILES.items():
        cert[name]={}
        for p in PROTOCOLS:
            row=cert[name][p]=solve(p,r)
            summary.append([name,p,row['worlds'],row['subsets_checked'],*row['by_rpc'],row['total'],' '.join(row['reads'])])
    (RESULT/'certificates.json').write_text(json.dumps(cert,indent=2)+'\n')
    with (RESULT/'bounds.csv').open('w',newline='') as f:
        wr=csv.writer(f)
        wr.writerow(['profile','protocol','worlds','subsets','Create','ControllerPublish','NodeStage','NodePublish','min','reads'])
        wr.writerows(summary)
    return cert
if __name__=='__main__':
    run()
    print((RESULT/'bounds.csv').read_text())
