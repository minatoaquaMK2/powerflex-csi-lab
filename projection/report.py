import json
from bounds import ROOT,RESULT,PROTOCOLS
import source

def read(file):return json.loads((RESULT/(file+'.json')).read_text())
def main():
    run=read('run')
    if not run['formal']:raise ValueError('Please rerun with --jar')
    x=read('search'); checks=read('checks')
    run.update(seed_start=checks['seed_start'],seed_end=checks['seed_end'])
    ev=json.loads((ROOT/'inputs/evidence.json').read_text())
    for r,c in zip(x,checks['stats']):
        assert r['proto']==c['proto'] and r['profile']==c['profile']
        r.update(c)
        stem=r['profile']+'_'+r['proto']
        r['diff']=(ROOT/'generated'/(stem+'.diff')).read_text()
    paths={}
    for p in PROTOCOLS:
        paths[p]=[]
        for row in source.path(p):
            anchor=row['sites'][0]
            paths[p].append(dict(site=row['key'],rpc=row['rpc'],op=row['op'],
                method=source.ENDPOINTS[row['op']][0],url=source.ENDPOINTS[row['op']][1],
                line=ev['manifest'][anchor[0]]['url']+'#L'+anchor[1:]))
    gaps={}
    for key,v in read('challenge').items():
        gaps[key]=dict(count=v['calls'],status=v['facts']['status'],binds=v['facts']['binds'],
            unsafe=v['facts']['unsafe'],trace=[row for row in v['timeline'] if row[0]>2500])
    payload=dict(plans=x,run=run,paths=paths,cuts=read('lower'),tlc=read('formal'),gaps=gaps)
    page=(ROOT/'index.in').read_text().replace('/*DATA*/',json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('</','<\\/'))
    (ROOT/'PowerFlex-CSI-Lab.html').write_text(page)
if __name__=='__main__':main()
