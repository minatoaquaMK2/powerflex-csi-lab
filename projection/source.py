"""Resolve manually selected Go call sites down to concrete SDK HTTP paths.
Usage: python3 source.py --driver DIR --sdk DIR --spec DIR
Without arguments, use the pinned, bundled evidence only.
"""
from pathlib import Path
import json, hashlib, re, argparse
BASE=Path(__file__).resolve().parent
EVID=BASE/'inputs/evidence.json'
PIN='ce06b85937171dc7e6a99e7ac58d9e5bb1865ef6'
REPOS={'driver':('dell/csi-powerflex',PIN),'sdk':('dell/goscaleio','v1.25.0'),
       'spec':('container-storage-interface/spec','v1.12.0')}
FILES={'m':'go.mod','c':'service/controller.go','s':'service/service.go',
       'n':'service/node.go','p':'service/publisher.go','g':'service/stager.go',
       'u':'service/nvme_utils.go','b':'service/mount.go','a':'instance.go',
       'h':'sdc.go','d':'sdt.go','v':'nvme_host.go','t':'system.go',
       'y':'types/v1/types.go','x':'spec.md',
       'f':'service/features/controller_publish_unpublish.feature',
       'j':'service/features/node_stage_unstage.feature',
       'k':'service/features/node_publish_unpublish.feature',
       'l':'service/features/service.feature'}
# Each edge is selected for the stated branch. A line reference is not a Go parser.
# Key, RPC, eligibility, operation, evidence chain. The last pair gives the SDK path & verb.
ROWS="""
C.resolve C all pool c787 c1207 a146 a200 a178 a178
C.commit C all create c787 c1207 a144 a156
C.name C retry lookup c801 a122 a124
C.receipt C all detail c809 c1194 c1195 s1720 a78 a90
C.poolName C cold pool c814 s1801 s1903 s1906 a200 a178 a178
C.install C all system c814 s1802 s1860 t54 a37 a37
C.check C all pool c819 s1790 s1780 a200 a178 a178
C.tail C all detail c848 c851 c1195 s1720 a78 a90
A.guid A all hosts c1791 s3405 s1754 h123 h49 h54
A.byName A NVMe hosts c1791 s3414 h123 h49 h54
A.status A all detail c1840 s1720 a78 a90
A.publisher A SDC hosts c1863 p122 s1754 h123 h49 h54
A.publisher A NVMe hosts c1863 p49 h123 h49 h54
A.map A SDC mapSdc c1863 p127 p167 h235 h239
A.map A NVMe mapHost c1863 p54 p95 v179 v183
S.discovery S NVMe targets n99 u145 u70 u46 d41 d45
S.exists S NVMe detail n113 g110 a78 a90
S.registry S NVMe system n113 g122 t54 a37 a37
S.connect S NVMe targets n113 g127 u46 d41 d45
""".strip().splitlines()
EXTRA="""m3 m16 m18 c221 c434 c705 c825 c830 c855 c857 c1377 c1380 c1383 c1775 c3231
s1748 s1813 s1814 s1815 s1864 s2623 s2624 s2627 s2693 s3306 a151 y1164 y1165 h130
n59 n62 n95 n254 n325 n334 n345 n361 n366 n605 n976 n986
g132 g149 g171 g178 u88 u131 p104 p176 p212 b379 b414 b629 b671 b677 b1411 b1427
x777 x778 x1264 x1318 x1360 x1372 x1389 x2321 x2324 x2386 x2445 x2457
f346 f507 f528 j24 k25""".split()
def repo(k):
    return 'spec' if k=='x' else ('sdk' if k in 'ahdvty' else 'driver')
def compile_data(roots,flat=False):
    manifest,lines={},{}
    for k,name in FILES.items():
        root=repo(k)
        path=roots[root]/(name.replace('/','_') if flat else name)
        data=path.read_bytes()
        blob=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
        url,ref=REPOS[root]
        manifest[k]={'path':name,'git_blob':blob,'url':f'https://github.com/{url}/blob/{ref}/{name}'}
        lines[k]=data.decode().splitlines()
    anchors=set(EXTRA)
    for row in ROWS:
        anchors.update(row.split()[4:])
    snippets={k:lines[k[0]][int(k[1:])-1].strip() for k in sorted(anchors) if k[0]!='x'}
    spec_refs={k:manifest["x"]["url"]+"#L"+k[1:] for k in EXTRA if k[0]=='x'}
    return {'manifest':manifest,'anchors':snippets,'spec_links':spec_refs}
def extract(e):
    seen={}
    rows=[]
    for line in ROWS:
        key,rpc,when,op,*sites=line.split()
        path=e['anchors'][sites[-2]]
        verb=e['anchors'][sites[-1]]
        fmt=re.search(r'"(/?api/[^"]+)"',path)[1]
        fmt='/'+fmt.lstrip('/').replace('%v','{sid}').replace('%s','{vid}')
        method=re.search(r'http\.Method(Get|Post)',verb)[1].upper()
        endpoint=[method,fmt]
        if op in seen: assert seen[op]==endpoint
        seen[op]=endpoint
        rows.append(dict(key=key,rpc=rpc,when=when,op=op,sites=list(dict.fromkeys(sites))))
    return seen,rows
def path(protocol,warm=False,retry=False):
    return [r for r in TRACE if r['when'] in {'all',protocol} or
            (r['when']=='cold' and not warm) or (r['when']=='retry' and retry)]
def baseline(protocol,warm=False):
    return [sum(r['rpc']==k for r in path(protocol,warm)) for k in "CASP"]
def save(file,data):
    file.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for r in REPOS: parser.add_argument('--'+r,type=Path)
    args=vars(parser.parse_args())
    evidence=json.loads(EVID.read_text())
    if any(args.values()):
        if not all(args.values()): parser.error('provide all 3 repository directories')
        actual=compile_data(args)
        assert actual==evidence,'revision mismatch'
        print('Git blobs and selected lines match')
    ENDPOINTS,TRACE=extract(evidence)
    for protocol in ['SDC','NVMe']:
        print(protocol,baseline(protocol),'warm',baseline(protocol,True))
    save(BASE/'results/paths.json',{'endpoints':ENDPOINTS,'selected_sites':TRACE})
elif EVID.exists():
    ENDPOINTS,TRACE=extract(json.loads(EVID.read_text()))
