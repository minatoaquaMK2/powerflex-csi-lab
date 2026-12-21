"""Does one extra read close the S -> P observation gap? Use a strong abstract
owner oracle, deliberately giving the read the best possible chance."""
from bounds import ROOT,PROTOCOLS
from runtime import execute,Scenario
from verify import load_plan,save
from sim import loopback
import difflib

def main():
    result={}
    with loopback() as send:
        for p in PROTOCOLS:
            f=ROOT/'generated'/('churn_'+p+'.py')
            orig=f.read_text()
            line="    if not io.bound():io.local_action('bind',ctx['volume']['id'])"
            assert orig.count(line)==1
            code=orig.replace(line,"""    if not io.bound():
        at(10)
        vol=get('P.owner','detail')
        if not vol or vol['mapped']!='self':raise Stop('MappingLost')
        at(20)
        io.local_action('bind',ctx['volume']['id'])""")
            target=ROOT/'generated'/('challenge_'+p+'.py')
            target.write_text(code)
            target.with_suffix('.diff').write_text(''.join(difflib.unified_diff(orig.splitlines(True),
                    code.splitlines(True),f.name,target.name)))
            for plan,case,s,expect in [
              ('churn','normal',Scenario(),'OK'),('churn','before',Scenario(stale=True),'wrong-owner'),
              ('challenge','normal',Scenario(),'OK'),('challenge','before',Scenario(stale=True),'MappingLost'),
              ('challenge','after',Scenario(race=True),'wrong-owner')]:
                r=execute(load_plan(plan,p),p,s,send,True)
                facts=r['facts']
                if expect=='wrong-owner':
                    assert facts['unsafe']==[expect] and facts['binds']==1 and facts['status']=='OK'
                else:
                    assert not facts['unsafe'] and facts['status']==expect and facts['binds']==int(expect=='OK')
                result[p+'/'+plan+'/'+case]=r
            for plan,alt in [('churn','before'),('challenge','after')]:
                a=result[p+'/'+plan+'/normal'];b=result[p+'/'+plan+'/'+alt]
                assert a['requests']==b['requests'] and a['facts']['local']==b['facts']['local']
    save('challenge.json',result)
    print('S/P challenge',len(result),'runs',sum(r['calls'] for r in result.values()),'HTTP calls')
    return result
if __name__=='__main__':main()
