------------------------------ MODULE Protocol -------------------------------
EXTENDS Naturals, Policies
CONSTANT Fault
VARIABLES p, pc, replay, created, maps, binds, owner, dev, allow, defect
vars == <<p,pc,replay,created,maps,binds,owner,dev,allow,defect>>
NV == p.proto="NVMe"
Hot == p.label="churn"
Has(k) == k \in p.kept /\ k # Fault
Flip(cond) == IF cond THEN BOOLEAN ELSE {FALSE}
Eligible == IF Fault="none" THEN Plans ELSE
           {q \in Plans: q.proto="NVMe" /\ q.label="churn"}
Init == /\ p \in Eligible /\ pc="C" /\ replay=FALSE
        /\ created=0 /\ maps=0 /\ binds=0 /\ owner="free"
        /\ dev="ready" /\ allow=FALSE /\ defect="ok"
\* C, A and S compare the policy with the semantic result before continuing.
\* A failed abstract request terminates. Each successful RPC may lose one ACK.
Create ==
 /\ pc="C"
 /\ \E poolMoved \in Flip(Hot /\ ~replay), outage \in Flip(p.label#"guarded" /\ ~replay),
       otherInstall \in BOOLEAN:
     LET reject == poolMoved /\ Has("C.check")
         fail == outage /\ Has("C.tail")
     IN /\ created'=IF created=0 THEN 1 ELSE created
        /\ pc'=IF reject \/ fail THEN "done" ELSE "ackC"
        /\ defect'=CASE reject#poolMoved -> "pool"
                       [] ~reject /\ fail#outage -> "readability"
                       [] ~reject /\ ~fail /\ otherInstall /\ ~Has("C.install") -> "receipt"
                       [] OTHER -> "ok"
 /\ UNCHANGED <<p,replay,maps,binds,owner,dev,allow>>
AckC ==
 /\ pc="ackC"
 /\ \/ /\ ~replay /\ replay'=TRUE /\ pc'="C" /\ owner'=owner
    \/ /\ pc'="A" /\ replay'=FALSE /\ owner' \in {"free","self","other","gone"}
 /\ UNCHANGED <<p,created,maps,binds,dev,allow,defect>>
Attach ==
 /\ pc="A"
 /\ \E changed \in Flip(Hot /\ owner="free"):
    LET seen == IF Has("A.status") THEN owner ELSE "free"
        issue == seen="free"
    IN /\ maps'=IF issue THEN maps+1 ELSE maps
       /\ defect'=CASE issue /\ owner#"free" -> "blind-map"
                      [] issue /\ changed /\ ~Has("A.publisher") -> "stale-host"
                      [] OTHER -> "ok"
       /\ owner'=IF issue THEN "self" ELSE owner
       /\ pc'=IF seen \in {"gone","other"} THEN "done" ELSE "ackA"
 /\ UNCHANGED <<p,replay,created,binds,dev,allow>>
AckA ==
 /\ pc="ackA"
 /\ \/ /\ ~replay /\ replay'=TRUE /\ pc'="A"
    \/ /\ pc'="S" /\ replay'=FALSE
 /\ UNCHANGED <<p,created,maps,binds,owner,dev,allow,defect>>
Stage ==
 /\ pc="S"
 /\ \E removed \in Flip(NV /\ ~replay), dereg \in Flip(NV /\ ~replay),
       rotate \in Flip(Hot /\ NV /\ ~replay):
    LET stop == (removed /\ Has("S.exists")) \/ (dereg /\ Has("S.registry"))
    IN /\ pc'=IF stop THEN "done" ELSE "ackS"
       /\ defect'=CASE stop#(removed \/ dereg) -> "stage"
                      [] ~stop /\ rotate /\ ~Has("S.connect") -> "portal"
                      [] OTHER -> "ok"
 /\ UNCHANGED <<p,replay,created,maps,binds,owner,dev,allow>>
AckS ==
 /\ pc="ackS"
 /\ \/ /\ ~replay /\ replay'=TRUE /\ pc'="S" /\ UNCHANGED <<dev,owner>>
    \/ /\ pc'="P" /\ replay'=FALSE /\ dev' \in {"ready","lost","bound"}
       /\ owner' \in (IF Fault \in {"before","checked"} THEN {"self","other"} ELSE {"self"})
 /\ UNCHANGED <<p,created,maps,binds,allow,defect>>
Lookup ==
 /\ pc="P"
 /\ LET seen == IF Fault="device" THEN "ready" ELSE dev
        check == Fault \in {"checked","after"}
    IN /\ allow'=(seen="ready" /\ (~check \/ owner="self"))
       /\ pc'=IF seen="lost" \/ (check /\ owner#"self") THEN "done" ELSE "gap"
 /\ UNCHANGED <<p,replay,created,maps,binds,owner,dev,defect>>
Gap ==
 /\ pc="gap"
 /\ owner' \in (IF Fault="after" THEN {"self","other"} ELSE {owner})
 /\ pc'="bind" /\ UNCHANGED <<p,replay,created,maps,binds,dev,allow,defect>>
Bind ==
 /\ pc="bind"
 /\ defect'=CASE allow /\ dev#"ready" -> "device"
                [] allow /\ owner#"self" -> "owner"
                [] ~allow /\ dev="ready" -> "missed-bind"
                [] OTHER -> "ok"
 /\ binds'=IF allow THEN binds+1 ELSE binds
 /\ dev'="bound" /\ pc'="ackP"
 /\ UNCHANGED <<p,replay,created,maps,owner,allow>>
AckP ==
 /\ pc="ackP"
 /\ \/ /\ ~replay /\ replay'=TRUE /\ pc'="P"
    \/ /\ pc'="done" /\ replay'=FALSE
 /\ UNCHANGED <<p,created,maps,binds,owner,dev,allow,defect>>
Next == Create \/ AckC \/ Attach \/ AckA \/ Stage \/ AckS \/ Lookup \/ Gap \/ Bind \/ AckP
        \/ (pc="done" /\ UNCHANGED vars)
Sound == defect="ok"
Once == created<=1 /\ maps<=1 /\ binds<=1
Order == (pc \notin {"C","done"} => created=1) /\ (pc \in {"S","ackS"} => owner="self")
============================================================================
