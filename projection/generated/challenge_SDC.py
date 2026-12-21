"""Executable projection. A synthesized file contains only the retained branches."""
from sim import Stop, NAME, CSI_ID, VID

def rpc(io, step, ctx, proto):
    get, ask, at = io.get, io.ask, io.at
    if step=='C':
        at(10)
        pool=next(x for x in get('C.resolve','pool') if x['name']=='Gold')
        requested=pool['id']
        code,r=ask('C.commit','create',dict(name=NAME,sizeGiB=8,pool=requested))
        if code==409:r=ask('C.name','lookup',{'name':NAME})[1]
        assert r['id']==VID
        at(20)
        v=get('C.receipt','detail')
        if not v:raise Stop('Unavailable')
        name=pool['name']
        at(30)
        inst=get('C.install','system')[0]['install']
        at(40)
        requested=next(x['id'] for x in get('C.check','pool') if x['name']=='Gold')
        if v['pool']!=requested or v['sizeGiB']!=8:raise Stop('AlreadyExists')
        receipt=dict(id=CSI_ID,pool=v['pool'],poolName=name,size=v['sizeGiB'],
                     stamp=v['stamp'],install=inst,name=v['name'])
        at(50)
        for i in range(101):
            at(50+3*i)
            if ask('C.tail','detail')[0]==200:break
        else:raise Stop('ReadFailure')
        return {'volume':receipt}
    assert ctx['volume']['id']==CSI_ID
    if step=='A':
        at(10)
        rows=get('A.guid','hosts')
        host=next((x for x in rows if x['guid']=='NODE'),None)
        nv=host is None
        if nv:
            rows=get('A.byName','hosts')
            host=next((x for x in rows if x['name']=='node'),None)
        if not host:raise Stop('HostNotFound')
        at(20)
        vol=get('A.status','detail')
        if not vol:raise Stop('NotFound')
        state=vol['mapped']
        at(30)
        rows=get('A.publisher','hosts')
        host=next(x for x in rows if x['name']=='node') if nv else next(x for x in rows if x['guid']=='NODE')
        if state=='other':raise Stop('FailedPrecondition')
        if state!='self':
            code,_=ask('A.map','mapHost' if nv else 'mapSdc',{'host':host['id']})
            if code!=200:raise Stop('Internal')
        return {'publish':{}}
    assert ctx['publish']=={}
    if step=='S':
        if proto=='NVMe':
            at(10)
            targets=get('S.discovery','targets')
            io.local_action('discover',targets[0])
            at(20)
            if not get('S.exists','detail'):raise Stop('NotFound')
            if not get('S.registry','system'):raise Stop('NotFound')
            at(30)
            targets=get('S.connect','targets')
            io.local_action('connect',targets[0])
        return {}
    assert step=='P'
    if io.lookup()=='lost':raise Stop('no-device')
    if not io.bound():
        at(10)
        vol=get('P.owner','detail')
        if not vol or vol['mapped']!='self':raise Stop('MappingLost')
        at(20)
        io.local_action('bind',ctx['volume']['id'])
    return {}
