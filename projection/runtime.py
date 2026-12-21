"""Runtime for the projected controller/node. Only the simulator sees the schedule."""
from dataclasses import dataclass, asdict, replace
from itertools import product
import heapq, random
from sim import Array, Stop, endpoint, VID, CSI_ID, NAME
from bounds import World, PROFILES, worlds
import source

PROFILES3 = ('guarded','late_gate','churn')
# Rewriting a site leaves the underlying validation in place unless explicitly
# testing an unsafe rule. Names come from source.py, not from the lower bound.
CHOICES = ('C.poolName','C.install','C.check','C.tail','A.byName','A.status',
           'A.publisher','S.exists','S.registry','S.connect')
def knobs(proto):
    return tuple(r['key'] for r in source.path(proto) if r['key'] in CHOICES)

@dataclass(frozen=True)
class Scenario:
    w: World = World()
    existing: str = ''     # '', 'ok', 'size', 'pool'
    busy: int = 0          # number of temporary read failures (101 = outage)
    pool_change: bool = False
    host_change: bool = False
    portal_change: bool = False
    lost: str = ''         # successful CSI replies dropped once, in RPC order
    skew: int = 0          # event offset inside causal intervals, not service time
    stale: bool = False    # deliberately OUTSIDE the three contracts
    race: bool = False     # change after last gateway read but before bind
    def compact(self):
        raw, default = asdict(self),asdict(Scenario())
        raw['w']={k:v for k,v in raw['w'].items() if v!=default['w'][k]}
        return {k:v for k,v in raw.items() if v!=default[k]}

def schedule(proto,profile,seed):
    """No code-dependent RNG calls. Coupled plans see the same logical timeline."""
    rng=random.Random(seed)
    def sometimes(n): return rng.randrange(n)==0
    def one(default,*others,n=7): return rng.choice(others) if sometimes(n) else default
    nv=proto=='NVMe'
    w=World(rng.choice('pq'),rng.choice([10,11]),rng.choice('ij'),True,
            one(rng.choice('hk'),'-',n=19),one('free','gone','other','self',n=3),
            not (nv and sometimes(9)),not (nv and sometimes(9)),
            rng.choice('ab') if nv else 'a',one('ready','lost','bound',n=4))
    hot=profile=='churn'
    return Scenario(w,one('','ok','size','pool',n=8),
           one(0,1,2,10,100,101,n=5) if profile!='guarded' else 0,
           hot and sometimes(8), hot and sometimes(3) and w.mapped=='free',
           hot and nv and sometimes(3), ''.join(c for c in 'CASP' if sometimes(5)),rng.randrange(1,9))

def grid(proto,profile):
    """Complete product over the stated finite core. Other dimensions are sampled."""
    hot=profile=='churn'
    for w in worlds(proto, PROFILES['guarded' if profile=='guarded' else 'late_gate']):
        for pc,hc,tc in product((False,True) if hot else (False,),
                     (False,True) if hot and w.mapped=='free' else (False,),
                     (False,True) if hot and proto=='NVMe' else (False,)):
            yield Scenario(replace(w,late=True),busy=0 if w.late else 101,
                           pool_change=pc,host_change=hc,portal_change=tc)

class Backend(Array):
    def perform(self,op,body):
        if op=='hosts' and self.host=='-': return 200,[]
        if op=='detail' and self.rpc=='C' and self.late and self.busy>0:
            self.busy-=1
            return 503,{}
        return super().perform(op,body)

class Clock:
    def __init__(self,sc,a,verbose):
        self.q=[]; self.a=a; self.now=-1; self.log=[] if verbose else None
        def add(t,tag,v): heapq.heappush(self.q,(t+sc.skew,tag,v))
        if sc.pool_change: add(31,'pool','replacement')
        add(901,'mapping',sc.w.mapped)
        if sc.host_change: add(1021,'host','new-host')
        if not sc.w.exists: add(1901,'delete',True)
        if not sc.w.registered: add(1911,'registered',False)
        if sc.portal_change: add(2021,'portal','new-portal')
        if sc.stale: add(2901,'mapping','other')
        if sc.race: add(3011,"mapping","other")
        add(2911,'device',sc.w.local)
        self.device='ready'
    def note(self,*data):
        if self.log is not None:self.log.append([self.now,*data])
    def tick(self,t):
        assert self.now<=t
        a=self.a
        while self.q and self.q[0][0]<=t:
            self.now,tag,v=heapq.heappop(self.q)
            self.note('env',tag,v)
            if tag=='mapping':
                if v=='gone':a.volume=None
                else:a.volume['mapped']=v
            elif tag=='delete':a.volume=None
            elif tag=='device':
                self.device=v
                a.bound=v=='bound'
            else:setattr(a,tag,v)
        self.now=t

class Port:
    """Elapsed virtual time, local observations and projected API are the only inputs."""
    def __init__(self,a,clock,transport):
        self.a=a; self.clock=clock; self.transport=transport; self.sites=[]
        self.local=[]; self.unsafe=[]; self.observed=[]; self.offset=0
    def at(self,relative):
        self.clock.tick(self.offset+relative)
    def ask(self,site,op,body=None):
        a=self.a
        if site=='C.tail':a.late=True
        if op.startswith('map'):
            if not a.volume or a.volume['mapped']!='free':self.unsafe.append('blind-map')
            if body['host']!=a.host:self.unsafe.append('stale-host')
        args=(*endpoint(op),body)
        code,reply=self.transport(a,*args) if self.transport else a.respond(*args)
        self.sites.append(site)
        self.clock.note('http',site,code,body,reply)
        return code,reply
    def get(self,site,op):
        return self.ask(site,op)[1]
    def local_action(self,tag,value):
        a=self.a
        if tag in ('discover','connect') and value!=a.portal:self.unsafe.append('stale-portal')
        if tag=='connect' and (not a.volume or not a.registered):self.unsafe.append('invalid-stage')
        if tag=='bind':
            if self.clock.device!='ready' or a.bound:self.unsafe.append('bad-bind')
            if not a.volume or a.volume['mapped']!='self':self.unsafe.append('wrong-owner')
            a.binds+=1
            a.bound=True
        self.clock.note('local',tag,value)
        self.local.append((tag,value))
    def lookup(self):
        self.local_action('lookup',self.clock.device)
        return self.clock.device
    def bound(self):return self.a.bound

def execute(fn,proto,sc,transport=None,verbose=False):
    a=Backend(proto,sc.w,'existing_'+sc.existing if sc.existing else '')
    a.busy=sc.busy; a.bound=False
    clock=Clock(sc,a,verbose); port=Port(a,clock,transport)
    ctx={}; status='OK'; replies=[]
    try:
        for i,rpc in enumerate('CASP'):
            for attempt in range(2):
                a.rpc=rpc; a.late=False
                port.offset=i*1000+500*attempt
                port.at(0); clock.note('start',rpc,attempt)
                # A new stack frame with only CSI data. No cached GET crosses retries.
                out=fn(port,rpc,ctx.copy(),proto)
                port.at(400)
                if rpc in sc.lost and not attempt:
                    clock.note('drop',rpc,out)
                    continue
                ctx.update(out)
                replies.append(rpc);clock.note('reply',rpc,out)
                break
    except Stop as err:
        status=str(err)
        clock.note('error',rpc,status)
    facts=dict(status=status,replies=''.join(replies),context=ctx,creates=a.created,
         map_attempts=a.attempts,maps=a.maps,binds=a.binds,local=port.local,unsafe=port.unsafe)
    out=dict(facts=facts,calls=len(a.trace),sites=port.sites)
    if verbose:
        out.update(timeline=clock.log,requests=a.trace,scenario=sc.compact(),by_rpc=a.counts())
    return out

def oracle(proto,s):
    """A separate outcome/effect specification. No GET selection or HTTP replay."""
    w=s.w; nv=proto=='NVMe'; ctx={}; replies=''; local=[]
    result=dict(creates=int(not s.existing),map_attempts=0,maps=0,binds=0,unsafe=[],context=ctx,local=local)
    def done(code):return dict(result,status=code,replies=replies)
    if s.existing in ('pool','size') or s.pool_change:return done('AlreadyExists')
    if s.busy>=101:return done('ReadFailure')
    ctx['volume']=dict(id=CSI_ID,pool=w.pool,poolName='Gold',size=8,stamp=w.stamp,install=w.install,name=NAME)
    replies+='C'
    if w.host=='-':return done('HostNotFound')
    if w.mapped=='gone':return done('NotFound')
    if w.mapped=='other':return done('FailedPrecondition')
    result['map_attempts']=result['maps']=int(w.mapped=='free')
    ctx['publish']={};replies+='A'
    if nv:
        portal='new-portal' if s.portal_change else w.portal
        local.append(('discover',w.portal))
        if not w.exists or not w.registered:return done('NotFound')
        local.append(('connect',portal))
        if 'S' in s.lost:local.extend([('discover',portal),('connect',portal)])
    replies+='S'
    local.append(('lookup',w.local))
    if w.local=='lost':return done('no-device')
    if w.local=='ready':
        local.append(('bind',CSI_ID))
        result['binds']=1
    if 'P' in s.lost:local.append(('lookup',w.local))
    replies+='P'
    return done('OK')
