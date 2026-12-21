---------------------------- MODULE GoSnapshots ----------------------------
EXTENDS Naturals, Sequences, Json
\* Only measured observations and injected input facts enter this model.
\* Previous successful acknowledgment, retries and post-state are recorded
\* independently of the Python shadow verdict.
VARIABLE z
Rows == JsonDeserialize("observations.json")
Init == z \in {Rows[i]:i \in DOMAIN Rows}
Next == UNCHANGED z
Flag(k) == \E i \in DOMAIN z.flags:z.flags[i]=k
Ok == z.code="OK"
C == z.rpc="C"
A == z.rpc="A"
S == z.rpc="S"
P == z.rpc="P"
NV == z.proto="nvme"
Effects ==
    /\ z.creates \in 0..1 /\ z.maps \in 0..1 /\ z.tries \in 0..1
    /\ z.maps <= z.tries /\ z.binds \in 0..1
    /\ z.priorCreates <= z.creates /\ z.priorMaps <= z.maps /\ z.priorBinds <= z.binds
    /\ (~P => z.binds=0)
    /\ (C => z.tries=0)
    /\ (z.maps>z.priorMaps => A)
    /\ (z.creates>z.priorCreates => C)
Flow ==
    /\ z.rpc \in {"C","A","S","P"}
    /\ IF z.previous="" THEN C
       ELSE IF z.previous=z.rpc
            THEN z.retry /\ (z.acknowledged \/ z.ambiguous)
            ELSE z.acknowledged /\
              ((z.previous="C" /\ A) \/ (z.previous="A" /\ S) \/ (z.previous="S" /\ P))
    /\ (Ok => z.replied)
    /\ (z.last /\ Ok => P)
    /\ (~Ok /\ ~z.last => z.again)
Receipt ==
    C => /\ (Ok => /\ ~Flag("repool") /\ ~Flag("wrongsize") /\ ~Flag("wrongpool")
                   /\ z.install=z.actualInstall /\ z.poolName=z.actualName
                   /\ z.hasID /\ z.capacityKiB=8388608)
         /\ (Ok /\ z.gate => z.tail=z.busy+1 /\ z.busy<=100)
         /\ (z.tail<=101)
         /\ (z.tail=101 /\ z.busy>=101 => ~Ok)
         /\ (z.tail>0 => z.tailLast)
Mapping ==
    A => /\ (Ok => z.owner=z.target /\ ~Flag("gone") /\ ~Flag("noHost") /\ ~Flag("other"))
         /\ ((Flag("other") \/ Flag("self") \/ Flag("gone") \/ Flag("noHost")) => z.tries=0)
         /\ (z.tries>z.priorTries => z.readStatus)
         /\ (z.maps>z.priorMaps => z.owner=z.target)
Staging ==
    S => IF NV
         THEN /\ (Ok => /\ ~Flag("deleted") /\ ~Flag("unregistered") /\ ~Flag("rotate")
                         /\ ~Flag("empty") /\ ~Flag("connector")
                         /\ z.readExists /\ z.readRegistry /\ z.connections=1)
              /\ ((Flag("unregistered") \/ Flag("deleted") \/ Flag("rotate")) => z.connections=0)
         ELSE Ok /\ z.connections=0 /\ z.calls=0
Binding ==
    P => /\ (Ok => z.binds=1 /\ z.owner=z.target /\ ~Flag("nodevice") /\ ~Flag("bindErr"))
         /\ (~Ok => z.binds=0)
         /\ z.calls=0
============================================================================
