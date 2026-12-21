"""Validate normal-path cuts independently, then model check selected programs' site sets."""
from pathlib import Path
import csv, hashlib, itertools, json, re, shutil, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
import bounds, derive
from bounds import ROOT,RESULT
from verify import save

def check(jar,module,config,log,bad=''):
    with tempfile.TemporaryDirectory() as td:
        d=Path(td)
        shutil.copy(ROOT/(module+'.tla'),d)
        if module=='Protocol':shutil.copy(RESULT/'Policies.tla',d)
        (d/(module+'.cfg')).write_text('INIT Init\nNEXT Next\n'+config+'\n')
        call=subprocess.run(['java','-XX:+UseParallelGC','-Xmx384m','-cp',str(jar),
                 'tlc2.TLC','-workers','1','-fp','0','-seed','42',module+'.tla'],
                 cwd=d,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=120)
        out=call.stdout.replace(td,'<work>')
    (RESULT/('tlc_'+log+'.txt')).write_text(out)
    states=re.search(r'([\d,]+) states generated, ([\d,]+) distinct states found',out)
    ok=call.returncode==0 and 'No error has been found' in out if not bad else (
       call.returncode!=0 and 'Invariant Sound is violated' in out and f'defect = "{bad}"' in out)
    if not ok or not states:raise RuntimeError(out[-3000:])
    return out,dict(test=log,expected=bad or 'pass',observed=bad or 'pass',
              generated=int(states[1].replace(',','')),distinct=int(states[2].replace(',','')))
def lower(jar,data,old):
    out,_=check(jar,'Epochs','INVARIANT Cuts','epochs')
    pat=r'<<\s*"W",\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*(\d+),\s*\{([^}]+)\}\s*>>'
    cuts={}
    for m,p,e,t,keys in re.findall(pat,out):
        cuts.setdefault(m+'_'+p,[]).append(dict(change=e,deadline=int(t),sites=re.findall(r'"([^"]+)"',keys)))
    assert len(cuts)==len(data)
    proof={}
    for it in data:
        m,p=it['profile'],it['proto'];key=m+'_'+p
        req=sorted(cuts[key],key=lambda c:(c['deadline'],c['change']))
        universe=sorted({k for c in req for k in c['sites']})
        def cover(s):return all(set(c['sites']).intersection(s) for c in req)
        first=next(g for n in range(len(universe)+1) for g in itertools.combinations(universe,n) if cover(g))
        writes=old['late_gate' if m=='churn' else m][p]['writes']
        lower=len(first)+len(writes)
        assert cover(it['sites']) and lower==it['calls']
        if m!='churn':assert lower==old[m][p]['total']
        proof[key]=dict(lower=lower,necessary_reads=first,writes=writes,witnesses=req)
    save('lower.json',proof)
    return proof
def main(jar,data):
    jar=Path(jar).resolve()
    (RESULT/'tlc_jar.sha256').write_text(hashlib.sha256(jar.read_bytes()).hexdigest()+'  tla2tools.jar\n')
    old=bounds.run()
    derive.run(jar,old)
    proof=lower(jar,data,old)
    items=[]
    for row in data:
        sites='{'+','.join('"'+s+'"' for s in row['sites'])+'}'
        items.append(f'[label |-> "{row["profile"]}",proto |-> "{row["proto"]}",kept |-> {sites}]')
    (RESULT/'Policies.tla').write_text('---------------- MODULE Policies ----------------\nPlans == {\n'+
             ',\n'.join(items)+'\n}\n=================================================\n')
    tests={'none':'','C.install':'receipt','C.check':'pool','C.tail':'readability',
         'A.status':'blind-map','A.publisher':'stale-host','S.exists':'stage','S.registry':'stage',
         'S.connect':'portal','device':'device','before':'owner','checked':'','after':'owner'}
    def run(fault):
        cfg='CONSTANT Fault = "'+fault+'"\nINVARIANT Sound Once Order'
        return check(jar,'Protocol',cfg,fault,tests[fault])[1]
    with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(run,tests))
    save('formal.json',results)
    print(results)
    return results
if __name__=='__main__':
    import sys
    main(sys.argv[1],json.loads((RESULT/'search.json').read_text()))
