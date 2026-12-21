----------------------------- MODULE Epochs --------------------------------
EXTENDS Naturals, TLC, FiniteSets
\* Normal-path information bound. These small one-coordinate worlds are
\* sufficient for a lower bound. There is no input plan, cost or baseline.
VARIABLES mode, proto, edit
NV == proto = "NVMe"
Hot == mode = "churn"
Gate == mode # "guarded"
Base == [pool |-> "p", stamp |-> 10, install |-> "i", match |-> TRUE,
         readable |-> TRUE, host |-> "h", mapped |-> "free", finalHost |-> "h",
         targets |-> "a", exists |-> TRUE, registered |-> TRUE, finalTargets |-> "a"]
Changes == {"pool","stamp","install","host","mapped"}
        \cup (IF Gate THEN {"readable"} ELSE {})
        \cup (IF Hot THEN {"match","finalHost"} ELSE {})
        \cup (IF NV THEN {"targets","exists","registered"} ELSE {})
        \cup (IF NV /\ Hot THEN {"finalTargets"} ELSE {})
Alt == CASE edit="pool" -> [Base EXCEPT !.pool="q"]
         [] edit="stamp" -> [Base EXCEPT !.stamp=11]
         [] edit="install" -> [Base EXCEPT !.install="j"]
         [] edit="match" -> [Base EXCEPT !.match=FALSE]
         [] edit="readable" -> [Base EXCEPT !.readable=FALSE]
         [] edit="host" -> [Base EXCEPT !.host="-",!.finalHost="-"]
         [] edit="mapped" -> [Base EXCEPT !.mapped="other"]
         [] edit="finalHost" -> [Base EXCEPT !.finalHost="k"]
         [] edit="targets" -> [Base EXCEPT !.targets="b",!.finalTargets="b"]
         [] edit="exists" -> [Base EXCEPT !.exists=FALSE]
         [] edit="registered" -> [Base EXCEPT !.registered=FALSE]
         [] edit="finalTargets" -> [Base EXCEPT !.finalTargets="b"]
\* Deadlines are part of the contract, including resolving the host before
\* volume status and discovering before connecting. Repeated reads within
\* an epoch are quotiented. Missing or failed paths stop at first difference.
Act(w,t) ==
 CASE t=0 -> <<"create",w.pool>>
   [] t=1 -> <<"receipt",w.stamp,w.install>>
   [] t=2 -> <<"acceptPool",w.match>>
   [] t=3 -> <<"returnCreate",w.readable>>
   [] t=4 -> <<"resolveHost",w.host # "-">>
   [] t=5 -> IF w.mapped="free" THEN <<"map",w.finalHost>> ELSE <<"conflict">>
   [] t=6 -> <<"discover",w.targets>>
   [] t=7 -> IF w.exists /\ w.registered THEN <<"connect",w.finalTargets>> ELSE <<"missing">>
Times == 0..(IF NV THEN 7 ELSE 5)
Reads == {<<"C.resolve",0>>,<<"C.receipt",1>>,<<"C.install",1>>,
          <<"A.guid",4>>,<<"A.status",5>>}
    \cup (IF Gate THEN {<<"C.tail",3>>} ELSE {})
    \cup (IF Hot THEN {<<"C.check",2>>,<<"A.publisher",5>>} ELSE {})
    \cup (IF NV THEN {<<"S.discovery",6>>,<<"S.exists",7>>,<<"S.registry",7>>} ELSE {})
    \cup (IF NV /\ Hot THEN {<<"S.connect",7>>} ELSE {})
Obs(w,k) ==
 LET rec == <<w.pool,w.stamp>> IN
 CASE k="C.resolve" -> <<w.pool>>
   [] k="C.receipt" -> rec
   [] k="C.install" -> <<w.install>>
   [] k="C.check" -> <<IF w.match THEN w.pool ELSE "r">>
   [] k="C.tail" -> IF w.readable THEN rec ELSE <<>>
   [] k="A.guid" -> <<w.host>>
   [] k="A.status" -> <<rec,w.mapped>>
   [] k="A.publisher" -> <<w.finalHost>>
   [] k="S.discovery" -> <<w.targets>>
   [] k="S.exists" -> IF w.exists THEN rec ELSE <<>>
   [] k="S.registry" -> IF w.registered THEN <<w.install>> ELSE <<>>
   [] k="S.connect" -> <<w.finalTargets>>
Init == /\ mode \in {"guarded","late_gate","churn"}
        /\ proto \in {"SDC","NVMe"}
        /\ edit \in Changes
Next == UNCHANGED <<mode,proto,edit>>
Cuts ==
 LET diff == {t \in Times: Act(Alt,t) # Act(Base,t)}
     first == CHOOSE t \in diff : \A j \in diff : t<=j
     cut == {r[1] : r \in {x \in Reads : x[2] <= first /\ Obs(Base,x[1]) # Obs(Alt,x[1])}}
 IN /\ diff # {} /\ cut # {}
    /\ PrintT(<<"W",mode,proto,edit,first,cut>>)
=============================================================================
