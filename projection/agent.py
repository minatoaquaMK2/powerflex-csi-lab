"""Counterexample-guided synthesis over source-level edits, not an LLM."""
import difflib, json, itertools
from functools import lru_cache
from dataclasses import fields,replace
from bounds import ROOT, RESULT, PROTOCOLS, World
from runtime import Scenario, schedule, execute, oracle, knobs, CHOICES, PROFILES3, grid
import source
GEN=ROOT/'generated'
TEMPLATE=(ROOT/'driver.py.in').read_text()
def emit(drop):
    lines=[]; on=True
    for line in TEMPLATE.splitlines(keepends=True):
        s=line.strip()
        if s.startswith('#? '):
            assert s[3:] in CHOICES
            on=s[3:] not in drop
        elif s=='#:':on=not on
        elif s=='#;':on=True
        elif on:lines.append(line)
    return ''.join(lines)
@lru_cache(maxsize=None)
def build(drop=()):
    d={}
    exec(compile(emit(drop),'<policy '+','.join(drop)+'>','exec'),d)
    return d['rpc']
def fail(proto,drop,s):
    got=execute(build(drop),proto,s)['facts']
    expect=oracle(proto,s)
    return {k:[v,got[k]] for k,v in expect.items() if v!=got[k]}
def minimize(proto,drop,s):
    """Delta debugging: remove one independent event or input at a time."""
    changed=True
    while changed:
        changed=False
        for obj in [s,s.w]:
            for f in fields(obj):
                if getattr(obj,f.name)==f.default:continue
                new=replace(obj,**{f.name:f.default})
                alt=new if obj is s else replace(s,w=new)
                if fail(proto,drop,alt):
                    s=alt; changed=True; break
            if changed:break
    for rpc in 'CASP':
        alt=replace(s,lost=s.lost.replace(rpc,''))
        if fail(proto,drop,alt):s=alt
    return s
def mutations(proto):
    opts=knobs(proto)
    return [d for n in range(len(opts),-1,-1) for d in itertools.combinations(opts,n)]
def synth(proto,profile):
    active=mutations(proto)
    total=len(active); trace=[]; examples=[]; tested=0
    # All switches save exactly one GET on a fresh success. Validate this
    # ordering using the actual executable stream before any candidate is tried.
    base=execute(build(),proto,Scenario())
    assert base['sites']==[r['key'] for r in source.path(proto)]
    for d in active:
        res=execute(build(d),proto,Scenario())
        assert res['sites']==[k for k in base['sites'] if k not in d]
    while active:
        d=active[0]
        trial=dict(round=len(trace)+1,drop=d,calls=base['calls']-len(d),remaining=len(active))
        trace.append(trial)
        for seed in range(256):
            s=schedule(proto,profile,seed)
            tested+=1
            if fail(proto,d,s):break
        else:
            seed=None
            for s in grid(proto,profile):
                tested+=1
                if fail(proto,d,s):break
            else:
                trial.update(result='accept',rejected=0)
                break
        ex=minimize(proto,d,s)
        examples.append(ex)
        trial.update(result='reject',seed=seed,raw=s.compact(),minimal=ex.compact(),diff=fail(proto,d,ex))
        before=len(active)
        active=[x for x in active if not fail(proto,x,ex)]
        trial.update(rejected=before-len(active))
    if not active:raise RuntimeError('unsatisfiable rewrite grammar')
    # Replay the learned counterexamples over ALL cheaper policies.
    losers=[x for x in mutations(proto) if len(x)>len(d)]
    assert all(any(fail(proto,x,ex) for ex in examples) for x in losers)
    name=profile+'_'+proto
    code=emit(d)
    (GEN/(name+'.py')).write_text(code)
    (GEN/(name+'.diff')).write_text(''.join(difflib.unified_diff(
        emit(()).splitlines(True),code.splitlines(True),'baseline.py',name+'.py')))
    r=execute(build(d),proto,Scenario(),verbose=True)
    return dict(proto=proto,profile=profile,grammar=total,trials=trace,drop=d,
        cheaper=len(losers),checks=tested,base=base['calls'],calls=r['calls'],
        vector=r['by_rpc'],sites=r['sites'])
def main():
    GEN.mkdir(exist_ok=True);RESULT.mkdir(exist_ok=True)
    (GEN/'baseline.py').write_text(emit(()))
    data=[]
    for proto in PROTOCOLS:
        for profile in PROFILES3:
            x=synth(proto,profile);data.append(x)
            print(proto,profile,x['calls'],x['drop'],len(x['trials']),flush=True)
    (RESULT/'search.json').write_text(json.dumps(data,indent=2)+'\n')
    return data
if __name__=='__main__':main()
