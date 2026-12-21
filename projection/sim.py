"""Restricted CSI projection & local stateful PowerFlex-shaped test double.
This file neither imports the Go driver nor performs mounts or NVMe operations.
"""
import json,http.client,threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from contextlib import contextmanager
from source import ENDPOINTS
from bounds import World
SID='0123456789abcdef'
VID='fe0123456789abcd'
NAME='testvol1'
CSI_ID=SID+'-'+VID
def endpoint(op):
    verb,path=ENDPOINTS[op]
    return verb,path.format(vid=VID,sid=SID)
ROUTES={endpoint(op):op for op in ENDPOINTS}
assert len(ROUTES)==len(ENDPOINTS)
def record(w):
    return dict(id=VID,name=NAME,pool=w.pool,sizeGiB=8,stamp=w.stamp,mapped='free')
class Array:
    def __init__(self,proto,w=World(),fault=''):
        self.p=proto
        self.w=w
        self.fault=fault
        self.volume=None
        self.created=self.maps=self.attempts=self.binds=0
        self.host=w.host
        self.pool=w.pool
        self.portal=w.portal
        self.registered=True
        self.trace=[]
        self.rpc='C'
        self.bound=w.local=='bound'
        self.late=False
        if fault.startswith('existing_'):
            self.volume=record(w)
            if fault=='existing_pool':self.volume['pool']='different'
            if fault=='existing_size':self.volume['sizeGiB']=16
    def respond(self,verb,path,body):
        op=ROUTES[(verb,path)]
        status,data=self.perform(op,body)
        self.trace.append(dict(rpc=self.rpc,operation=op,verb=verb,path=path,status=status,body=body,response=data))
        return status,data
    def perform(self,op,body):
        if op=='pool':
            return 200,[{'id':self.pool,'name':'Gold'}]
        if op=='create':
            if self.volume:return 409,{'err':'name in use'}
            assert body=={'name':NAME,'sizeGiB':8,'pool':self.pool}
            self.volume=record(self.w)
            self.created+=1
            if self.fault=='pool_rebound':self.pool='new-pool'
            return 200,{'id':VID}
        if op=='lookup':
            assert body['name']==NAME and self.volume
            return 200,{'id':VID}
        if op=='detail':
            if self.rpc=='C' and self.late and not self.w.late:return 503,{}
            if not self.volume:return 404,{}
            return 200,self.volume.copy()
        if op=='system':
            return 200,[dict(id=SID,install=self.w.install)] if self.registered else []
        if op=='hosts':
            row={'id':self.host,'guid':'NODE' if self.p=='SDC' else 'UNUSED',
                 'name':'node' if self.p=='NVMe' else 'unused'}
            return 200,[row]
        if op.startswith('map'):
            self.attempts+=1
            if not self.volume:return 404,{}
            if body['host']!=self.host:return 404,{}
            if self.volume['mapped']!='free':return 409,{}
            self.maps+=1
            self.volume['mapped']='self'
            return 200,{}
        if op=='targets':return 200,[self.portal]
        raise ValueError(op)
    def counts(self):
        return [sum(e['rpc']==k for e in self.trace) for k in 'CASP']

@contextmanager
def loopback():
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.0'
        def do_GET(self):
            n=int(self.headers.get('Content-Length',0))
            body=json.loads(self.rfile.read(n)) if n else None
            status,result=self.server.array.respond(self.command,self.path,body)
            data=json.dumps(result).encode()
            self.send_response(status)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_POST=do_GET
        def log_message(self,*args):pass
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,args=(.02,),daemon=True)
        thread.start()
        def transport(array,verb,path,body):
            server.array=array
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)
            try:
                conn.request(verb,path,None if body is None else json.dumps(body))
                response=conn.getresponse()
                return response.status,json.loads(response.read())
            finally:conn.close()
        try:yield transport
        finally:server.shutdown();thread.join()

class Stop(Exception):pass
class Chain:
    def __init__(self,a,reads=None,transport=None,mutant=''):
        self.a=a
        self.baseline=reads is None
        self.reads=set(reads or [])
        self.mutant=mutant
        self.transport=transport
        self.events=[]
        self.local=[]
        self.receipt=None
        self.publish_context=None
    def ask(self,op,body=None):
        args=(*endpoint(op),body)
        if self.transport:return self.transport(self.a,*args)
        return self.a.respond(*args)
    def get(self,op):return self.ask(op)[1]
    def uses(self,key):
        return self.baseline or key in self.reads
    def fail(self,t,reason):
        self.events.append((t,(reason,)))
        raise Stop(reason)
    def create(self,warm=False):
        self.a.rpc='C'
        self.a.late=False
        poolrow=next(x for x in self.get('pool') if x['name']=='Gold')
        requested=poolrow['id']
        self.events.append((0,('create',requested)))
        status,reply=self.ask('create',dict(name=NAME,sizeGiB=8,pool=requested))
        if status==409:
            reply=self.ask('lookup',{'name':NAME})[1]
        assert reply['id']==VID
        vol=self.get('detail')
        if not vol:self.fail(1,'Unavailable')
        if self.baseline and not warm:
            name=next((x['name'] for x in self.get('pool') if x['id']==vol['pool']),'')
        else:name=poolrow['name']
        inst=self.get('system')[0]['install'] if self.uses('C.system') else 'i'
        if self.baseline:requested=next(x['id'] for x in self.get('pool') if x['name']=='Gold')
        if ((self.mutant!='skip-pool' and vol['pool']!=requested) or
            (self.mutant!='skip-size' and vol['sizeGiB']!=8)):
            self.fail(1,'AlreadyExists')
        self.receipt={'id':CSI_ID,'pool':vol['pool'],'poolName':name,'size':vol['sizeGiB'],
                      'stamp':vol['stamp'],'install':inst,'name':vol['name']}
        self.events.append((1,('receipt','v',vol['pool'],vol['sizeGiB'],vol['stamp'],inst)))
        # read after the receipt was constructed. Retry budget matches driver loop.
        if self.uses('C.tail'):
            self.a.late=True
            ok=False
            for _ in range(101):
                if self.ask('detail')[0]==200:ok=True;break
            self.events.append((2,('readable',ok)))
            if not ok:raise Stop('ReadFailure')
        return self.receipt.copy()
    def attach(self,volume):
        self.a.rpc='A'
        assert volume['id']==CSI_ID
        rows=self.get('hosts')
        host=next((x for x in rows if x['guid']=='NODE'),None)
        nv=host is None
        if nv:
            if self.baseline:rows=self.get('hosts')
            host=next(x for x in rows if x['name']=='node')
        if self.uses('A.detail') and self.mutant!='reuse-C-at-A':
            vol=self.get('detail')
            if not vol:self.fail(3,'NotFound')
            state=vol['mapped']
        else:state='free'
        if self.a.fault=='host_rebound':self.a.host='replaced'
        if self.baseline:
            rows=self.get('hosts')
            host=next(x for x in rows if x['name']=='node') if nv else next(x for x in rows if x['guid']=='NODE')
        if state=='other':self.fail(3,'FailedPrecondition')
        if state=='self':
            self.events.append((3,('already',)))
        else:
            code,_=self.ask('mapHost' if nv else 'mapSdc',{'host':host['id']})
            if code!=200:self.fail(3,'Internal')
            self.events.append((3,('map',host['id'])))
        self.publish_context={}
        return {}
    def stage(self,volume,context):
        self.a.rpc='S'
        assert volume['id']==CSI_ID and context=={}
        if self.a.p=='SDC':
            self.events.append((4,('noop',)))
            return
        first=self.get('targets')
        self.local.append(['discover',first[0]])
        if self.a.fault=='target_rotated':self.a.portal='replacement'
        if self.uses('S.detail') and self.mutant!='reuse-A-at-S':
            if not self.get('detail'):self.fail(4,'NotFound')
        if self.uses('S.system') and self.mutant!='reuse-system':
            if not self.get('system'):self.fail(4,'NotFound')
        second=self.get('targets') if self.baseline else first
        self.local.append(['connect-input',second[0]])
        # Abstract the portal delivered to the connector, not actual I/O success.
        self.events.append((4,('stage',second[0])))
    def publish(self,volume,context):
        self.a.rpc='P'
        assert volume['id']==CSI_ID and context=={}
        if self.mutant!='skip-device':
            self.local.append(['lookup','nguid' if self.a.p=='NVMe' else 'sdc'])
            if self.a.w.local=='lost':self.fail(5,'no-device')
        if self.a.bound:
            self.events.append((5,('already',)))
        else:
            self.a.binds+=1
            self.a.bound=True
            self.local.append(['bind',volume['id']])
            self.events.append((5,('bind',)))
    def run(self,warm=False):
        a=self.a
        try:
            # RPC boundaries transmit only a CSI receipt and publish context.
            # Changes below belong to the environment, never to the policy.
            receipt=self.create(warm)
            if a.w.mapped=='gone':a.volume=None
            else:a.volume['mapped']=a.w.mapped
            context=self.attach(receipt)
            if not a.w.exists:a.volume=None
            a.registered=a.w.registered
            self.stage(receipt,context)
            self.publish(receipt,context)
            return 'OK'
        except Stop as err:return str(err)
