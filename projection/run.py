"""Offline reconstruction. Standard library, plus Java/TLC when --jar is supplied."""
from argparse import ArgumentParser
from pathlib import Path
import sys,json,hashlib
from bounds import ROOT,RESULT
import agent,verify,formal,challenge
def main():
    if not __debug__:sys.exit('Assertions must be enabled. Run without -O.')
    p=ArgumentParser(description=__doc__)
    p.add_argument('--jar',type=Path,help='path to tla2tools.jar v1.7.4')
    p.add_argument('--n',type=int,default=10000,help='independent DST seeds per profile and protocol')
    args=p.parse_args()
    if args.n<1:p.error('n must be positive')
    if args.jar and not args.jar.is_file():p.error('TLC jar not found')
    # Prevent old formal outputs from being presented as fresh results.
    RESULT.mkdir(exist_ok=True)
    for f in ['run.json','formal.json','lower.json']:
        (RESULT/f).unlink(missing_ok=True)
    data=agent.main()
    checks=verify.main(data,args.n)
    r=challenge.main()
    if args.jar:
        formal.main(args.jar,data)
    else:
        import bounds
        ref=bounds.run()
        for x in data:
            if x['profile']!='churn':assert ref[x['profile']][x['proto']]['total']==x['calls']
        print('No JVM run. Previous TLC logs, if present, are archival only. Pass --jar to regenerate the complete report.')
    verify.save('run.json',dict(python=sys.version.split()[0],formal=bool(args.jar),
          grid=sum(x['grid']['cases'] for x in checks['stats']),loss=sum(x['loss_grid'] for x in checks['stats']),
          dst=args.n*len(data),wire_runs=len(r)+checks['wire']['runs'],
          wire_calls=sum(x['calls'] for x in r.values())+checks['wire']['requests'],
          generated={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted((ROOT/'generated').glob('*.py'))}))
    if args.jar:
        import report
        report.main()
    print((RESULT/'run.json').read_text())
if __name__=='__main__':main()
