"""Executable validation on a disjoint seed range, targeted controls and loopback."""
import json, sys, csv, hashlib, runpy
from collections import Counter
from itertools import product
from bounds import ROOT, RESULT, PROTOCOLS, World
from runtime import Scenario, schedule, grid, execute, oracle, PROFILES3
from sim import loopback, Array, Chain
import source

def save(name,d):
    (RESULT/name).write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
def load_plan(name,proto):
    f='baseline' if name=='baseline' else name+'_'+proto
    return runpy.run_path(str(ROOT/'generated'/(f+'.py')))['rpc']
def measurements(item,n):
    p,m=item['proto'],item['profile']
    b,w=load_plan('baseline',p),load_plan(m,p)
    metrics={}
    for tag,stream in [('grid',grid(p,m)),('holdout',(schedule(p,m,k) for k in range(10000,10000+n)))]:
        outcomes=Counter(); flags=Counter();before=after=0
        hist=Counter()
        for i,s in enumerate(stream):
            a=execute(b,p,s);z=execute(w,p,s)
            ref=oracle(p,s)
            if not (a['facts']==z['facts']==ref):
                raise AssertionError((p,m,tag,i,s,a,z,ref))
            assert z['calls']<=a['calls']
            before+=a['calls'];after+=z['calls'];outcomes[ref['status']]+=1
            hist[a['calls']-z['calls']]+=1
            for rpc in set(s.lost)&set(ref['replies']):flags['dropped_'+rpc]+=1
            for k in ('pool_change','host_change','portal_change','busy','existing'):
                if getattr(s,k):flags[k]+=1
        metrics[tag]=dict(cases=sum(outcomes.values()),mismatch=0,original=before,optimized=after,
                         outcomes=dict(outcomes),scheduled=dict(sorted(flags.items())),saved_hist=dict(sorted(hist.items())))
    # Complete loss-mask x tail-boundary tests with otherwise nominal inputs.
    count=0
    for bits in product((0,1),repeat=4):
        for busy in ([0] if m=='guarded' else [0,1,99,100,101]):
            s=Scenario(lost=''.join(r for r,x in zip('CASP',bits) if x),busy=busy)
            a=execute(b,p,s);z=execute(w,p,s)
            assert a['facts']==z['facts']==oracle(p,s)
            count+=1
    metrics['loss_grid']=count
    print(p,m,metrics['grid']['cases'],metrics['holdout']['outcomes'],flush=True)
    return dict(profile=m,proto=p,**metrics)
def wire_and_controls(data):
    samples={}; neg={}; outside={};stats=[]; total=0
    with loopback() as send:
        for p in PROTOCOLS:
            for label in ('baseline',*PROFILES3):
                fn=load_plan(label,p)
                policy=next((x for x in data if x['proto']==p and x['profile']==label),None)
                picks={'fresh':Scenario(),'lost_all':Scenario(lost='CASP'),
                  'conflict':Scenario(World(mapped='other')),'device':Scenario(World(local='lost'))}
                if label!='guarded':picks['outage']=Scenario(busy=101)
                if label in ('churn','baseline'):
                    picks['rebind']=Scenario(host_change=True,portal_change=p=='NVMe')
                    picks['pool']=Scenario(pool_change=True)
                if p=='NVMe':picks['removed']=Scenario(World(exists=False))
                for case,s in picks.items():
                    rec=execute(fn,p,s,send,True)
                    assert rec['facts']==oracle(p,s)
                    assert len(rec['sites'])==rec['calls']
                    if case=='fresh':
                        if policy:
                            assert rec['by_rpc']==policy['vector'] and rec['sites']==policy['sites']
                        else:
                            assert rec['sites']==[a['key'] for a in source.path(p)]
                            old=Chain(Array(p))
                            assert old.run()=='OK' and old.a.trace==rec['requests']
                    total+=rec['calls']
                    samples['/'.join([p,label,case])]=rec
                    stats.append([p,label,case,rec['facts']['status'],*rec['by_rpc'],rec['calls']])
            # Same schedule, different environmental contracts.
            for name,s,left,right in [
              ('outage',Scenario(busy=101),'guarded','late_gate'),
              ('pool',Scenario(pool_change=True),'late_gate','churn'),
              ('host',Scenario(host_change=True),'late_gate','churn'),
              ('target',Scenario(portal_change=True),'late_gate','churn')]:
                if name=='target' and p=='SDC':continue
                bad,good=[execute(load_plan(lbl,p),p,s,verbose=True) for lbl in (left,right)]
                assert bad['facts']!=oracle(p,s)==good['facts']
                neg[p+'/'+name]=dict(rejected=bad,accepted=good,old=left,new=right)
            for label in ('baseline',*PROFILES3):
                fn=load_plan(label,p)
                a,b=[execute(fn,p,Scenario(stale=k),verbose=True) for k in (False,True)]
                assert a['requests']==b['requests'] and a['facts']['local']==b['facts']['local']
                assert b['facts']['unsafe']==['wrong-owner'] and b['facts']['status']=='OK'
                outside[p+'/'+label]=b
    save('loopback.json',samples); save('counterexamples.json',neg);save('out_of_scope.json',outside)
    with (RESULT/'wire.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow('protocol plan case result C A S P requests'.split());w.writerows(stats)
    return dict(runs=len(stats),requests=total,cross_contract_rejections=len(neg),stale_device_witnesses=len(outside))
def main(data,n):
    stats=[measurements(row,n) for row in data]
    summary=dict(stats=stats,seed_start=10000,seed_end=10000+n-1,wire=wire_and_controls(data))
    print(summary['wire'])
    save('checks.json',summary)
    return summary
if __name__=='__main__':
    main(json.loads((RESULT/'search.json').read_text()),10000)
