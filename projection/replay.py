"""Replay a search round or a seed against the same executable code."""
from argparse import ArgumentParser
import json
from bounds import RESULT
from runtime import PROFILES3, Scenario, schedule, execute, oracle
from agent import build
from verify import load_plan
from bounds import World
def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('protocol',choices=['SDC','NVMe'])
    parser.add_argument('profile',choices=PROFILES3)
    g=parser.add_mutually_exclusive_group()
    g.add_argument('--seed',type=int)
    g.add_argument('--round',type=int,help='rejected or accepted round, 1-based')
    g.add_argument('--case',choices=['fresh','lost','conflict','pool','host','outage','rotate','before','after'],default='fresh')
    args=parser.parse_args()
    p,m=args.protocol,args.profile
    fn=load_plan(m,p)
    if args.round is not None:
        row=next(r for r in json.loads((RESULT/'search.json').read_text()) if r['proto']==p and r['profile']==m)
        trial=next(t for t in row['trials'] if t['round']==args.round)
        fn=build(tuple(trial['drop']))
        d=trial.get('minimal',{}).copy()
        s=Scenario(w=World(**d.pop('w',{})),**d)
    elif args.seed is not None:s=schedule(p,m,args.seed)
    else:
        s={'fresh':Scenario(),'lost':Scenario(lost='CASP'),'conflict':Scenario(World(mapped='other')),
           'pool':Scenario(pool_change=True),'host':Scenario(host_change=True),'outage':Scenario(busy=101),
           'rotate':Scenario(portal_change=True),'before':Scenario(stale=True),'after':Scenario(race=True)}[args.case]
    funcs={'baseline':load_plan('baseline',p),'selected':fn}
    if s.stale or s.race:funcs['extra_read']=load_plan('challenge',p)
    print('scenario',s.compact())
    for name,policy in funcs.items():
        r=execute(policy,p,s,verbose=True)
        print('\n',name,r['calls'],r['by_rpc'])
        for row in r['timeline']:print(*row)
        print('result:',r['facts'])
        if not (s.stale or s.race):print('matches reference outcome:',r['facts']==oracle(p,s))
if __name__=='__main__':main()
