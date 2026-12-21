"""Turn TLC distinguishing sets into a minimum query budget without input plans."""
from pathlib import Path
from itertools import combinations
from collections import defaultdict
import csv, json, re, shutil, subprocess, tempfile
from bounds import ROOT,RESULT,PROFILES,PROTOCOLS
def environments():
    defs=[]
    for name,c in PROFILES.items():
        for p in PROTOCOLS:
            fields=dict(gate=c.gate,trust=c.trusted_system,regEpoch=c.registry_epoch,
                        exclusive=c.exclusive,noDelete=c.no_delete)
            flags=', '.join(f'{k} |-> {str(v).upper()}' for k,v in fields.items())
            defs.append(f'[name |-> "{name}", proto |-> "{p}", {flags}]')
    return '--------------- MODULE Environments ---------------\nEnvironmentsSet == {\n'+',\n'.join(defs)+'\n}\n===================================================\n'
def run(jar,cert=None):
    (RESULT/'Environments.tla').write_text(environments())
    with tempfile.TemporaryDirectory() as tmp:
        wd=Path(tmp)
        shutil.copy(ROOT/'Requirements.tla',wd)
        shutil.copy(RESULT/'Environments.tla',wd)
        (wd/'Requirements.cfg').write_text('INIT Init\nNEXT Next\nINVARIANT ExportCuts ExportWrites\n')
        r=subprocess.run(['java','-XX:+UseParallelGC','-Xmx512m','-cp',str(jar),'tlc2.TLC',
           '-workers','1','-fp','0','-seed','42','Requirements.tla'],cwd=wd,text=True,
           stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
        text=r.stdout.replace(tmp,'<work>')
        if r.returncode!=0 or 'No error has been found' not in text:raise RuntimeError(text[:1800]+'\n'+text[-800:])
    pattern=r'<<\s*"CUT",\s*"([^"]+)",\s*"([^"]+)",\s*\{([^}]+)\}\s*>>'
    groups=defaultdict(set)
    for name,p,keys in re.findall(pattern,text):
        group=frozenset(re.findall(r'"([^"]+)"',keys))
        assert group
        groups[name,p].add(group)
    wpat=r'<<\s*"WRITES",\s*"([^"]+)",\s*"([^"]+)",\s*(\d+)\s*>>'
    effects={(n,p):int(cost) for n,p,cost in re.findall(wpat,text)}
    assert set(effects)==set(groups)
    cleaned='\n'.join(x for x in re.sub(pattern,'',text).splitlines() if x.strip())
    assert '"CUT"' not in cleaned and len(groups)==len(PROFILES)*len(PROTOCOLS),cleaned[:500]
    (RESULT/'tlc_requirements.txt').write_text(cleaned+'\n')
    proofs={}
    with (RESULT/'from_tla.csv').open('w',newline='') as out:
        wr=csv.writer(out)
        wr.writerow(['profile','protocol','minimal_GETs','required_writes','total','chosen_reads'])
        for (name,p),family in sorted(groups.items()):
            cuts=[s for s in family if not any(a<s for a in family)]
            alphabet=sorted(set.union(set(),*family))
            best=next(q for n in range(len(alphabet)+1) for q in combinations(alphabet,n)
                      if all(set(q)&s for s in cuts))
            # For new, free, device-ready base history, only create and map
            # can induce the two specified backend changes.
            writes=effects[name,p]
            wr.writerow([name,p,len(best),writes,len(best)+writes,' '.join(best)])
            proofs[name+'/'+p]=dict(minimal_cuts=sorted(sorted(s) for s in cuts),
                                   all_distinct_cuts=sorted(sorted(s) for s in family),selected=best)
            if cert is not None:
                row=cert[name][p]
                assert len(best)+writes==row['total']
                assert {frozenset(q['distinguish']) for q in row['certificates']}==set(cuts)
    (RESULT/'tla_cuts.json').write_text(json.dumps(proofs,indent=2)+'\n')
    print('TLC-derived distinguishing constraints:',len(proofs),'profiles/protocols')
if __name__=='__main__':
    import sys
    run(Path(sys.argv[1]).resolve())
