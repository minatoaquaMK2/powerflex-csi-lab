-------------------------- MODULE Requirements --------------------------
EXTENDS Naturals, FiniteSets, TLC, Environments

\* A relational specification. No candidate plans, counts or baseline paths.
\* Compare the canonical success history to each legal alternative at the
\* first deadline with a different required action, before any blind write.
VARIABLES cfg, w
Base == [pool |-> "p", stamp |-> 10, install |-> "i", late |-> TRUE,
         host |-> "h", mapping |-> "free", exists |-> TRUE, registered |-> TRUE,
         portal |-> "a", device |-> "ready"]
NV == cfg.proto = "NVMe"
Histories ==
    [pool : {"p","q"}, stamp : {10,11},
     install : IF cfg.trust THEN {"i"} ELSE {"i","j"},
     late : IF cfg.gate THEN BOOLEAN ELSE {TRUE},
     host : {"h","k"},
     mapping : IF cfg.exclusive THEN {"free"} ELSE {"free","self","other","gone"},
     exists : IF NV /\ ~cfg.noDelete THEN BOOLEAN ELSE {TRUE},
     registered : IF NV /\ ~cfg.trust /\ ~cfg.regEpoch THEN BOOLEAN ELSE {TRUE},
     portal : IF NV THEN {"a","b"} ELSE {"a"},
     device : {"ready","bound","lost"}]
Init == /\ cfg \in EnvironmentsSet
        /\ w \in Histories
Next == UNCHANGED <<cfg,w>>

Required(x,t) ==
    CASE t = 0 -> <<"create",x.pool>>
      [] t = 1 -> <<"receipt","v",8,x.pool,x.stamp,x.install>>
      [] t = 2 -> <<"postCheck",~cfg.gate \/ x.late>>
      [] t = 3 -> CASE x.mapping = "free" -> <<"map",x.host>>
                    [] x.mapping = "self" -> <<"successWithoutMap">>
                    [] x.mapping = "other" -> <<"conflict">>
                    [] OTHER -> <<"missing">>
      [] t = 4 -> CASE ~NV -> <<"noop">>
                    [] ~x.exists \/ ~x.registered -> <<"missing">>
                    [] OTHER -> <<"stage",x.portal>>
      [] OTHER -> CASE x.device = "lost" -> <<"noDevice">>
                    [] x.device = "bound" -> <<"already">>
                    [] OTHER -> <<"bind">>
TimedReads == {<<"C.pool",0>>, <<"C.detail",1>>, <<"C.system",1>>,
               <<"A.hosts",3>>, <<"A.detail",3>>}
              \cup (IF cfg.gate THEN {<<"C.tail",2>>} ELSE {})
              \cup (IF NV THEN {<<"S.targets",4>>,<<"S.detail",4>>,<<"S.system",4>>} ELSE {})
Observe(x,k) ==
    LET d == <<"v",x.pool,8,x.stamp>> IN
    CASE k = "C.pool" -> <<x.pool>>
      [] k = "C.detail" -> <<d,"free">>
      [] k = "C.system" -> <<x.install>>
      [] k = "C.tail" -> IF x.late THEN <<d,"free">> ELSE <<>>
      [] k = "A.hosts" -> <<x.host>>
      [] k = "A.detail" -> IF x.mapping = "gone" THEN <<>> ELSE <<d,x.mapping>>
      [] k = "S.targets" -> <<x.portal>>
      [] k = "S.detail" -> IF x.exists THEN <<d,"self">> ELSE <<>>
      [] k = "S.system" -> IF x.registered THEN <<x.install>> ELSE <<>>
Candidates(t) ==
    {r[1] : r \in {k \in TimedReads :
           k[2] <= t /\ Observe(w,k[1]) # Observe(Base,k[1])}}
\* Allowed effect primitives are supplied by the API contract.
Effects == {<<"C.create","created">>, <<"A.map","mapped">>}
GoalFacts == {"created","mapped"}
Achieves(q) == GoalFacts \subseteq {x[2] : x \in q}
MinWrites == CHOOSE n \in 0..Cardinality(Effects) :
          /\ \E q \in SUBSET Effects : Cardinality(q) = n /\ Achieves(q)
          /\ \A q \in SUBSET Effects : Cardinality(q) < n => ~Achieves(q)
ExportWrites == IF w = Base THEN PrintT(<<"WRITES",cfg.name,cfg.proto,MinWrites>>) ELSE TRUE
ExportCuts ==
    LET diff == {t \in 0..5 : Required(w,t) # Required(Base,t)}
    IN IF diff = {} THEN TRUE
       ELSE LET t == CHOOSE i \in diff : \A j \in diff : i <= j
            IN IF t = 5 THEN w.device # Base.device
               ELSE /\ Candidates(t) # {}
                    /\ PrintT(<<"CUT",cfg.name,cfg.proto,Candidates(t)>>)
=========================================================================
