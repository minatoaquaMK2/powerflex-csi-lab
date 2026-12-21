--------------------------- MODULE Contenders ----------------------------
EXTENDS Naturals, FiniteSets, Json
CONSTANT Weak
VARIABLES pc, owner, tries, writes, response, same, lose
A == 1..2
Node(i) == IF same THEN 1 ELSE i
vars == <<pc,owner,tries,writes,response,same,lose>>
Init == /\ same \in BOOLEAN /\ lose \in BOOLEAN
        /\ pc=[i \in A |-> "read"] /\ owner=0
        /\ tries=0 /\ writes=0 /\ response=[i \in A |-> "-"]
Read(i) ==
    /\ pc[i]="read"
    /\ pc'=[pc EXCEPT ![i]=IF owner=0 THEN "write" ELSE "done"]
    /\ response'=[response EXCEPT ![i]=
            IF owner=0 THEN "-" ELSE IF owner=Node(i) THEN "OK" ELSE "FailedPrecondition"]
    /\ UNCHANGED <<tries,writes,owner,same,lose>>
Write(i) ==
    /\ pc[i]="write"
    /\ LET allowed == owner=0 \/ Weak
       IN /\ pc'=[pc EXCEPT ![i]="done"]
          /\ tries'=tries+1
          /\ owner'=IF allowed THEN Node(i) ELSE owner
          /\ writes'=IF allowed THEN writes+1 ELSE writes
          /\ response'=[response EXCEPT ![i]=
                IF ~allowed \/ (lose /\ writes=0) THEN "Internal" ELSE "OK"]
    /\ UNCHANGED <<same,lose>>
Done == \A i \in A : pc[i]="done"
Next == (\E i \in A : Read(i) \/ Write(i)) \/ (Done /\ UNCHANGED vars)
OneWrite == writes<=1
SingleWinner == \A i \in A : response[i]="OK" => owner=Node(i)
\* Every final abstract state must appear in a completed Go history.
Observed == JsonDeserialize("actors.json")
Match(t) ==
    /\ t.same=same /\ t.ambiguous=lose /\ t.weak=Weak
    /\ t.tries=tries /\ t.writes=writes /\ t.owner+1=owner
    /\ \A i \in A : t.first[i]=response[i] /\
        t.retry[i]=(IF owner=Node(i) THEN "OK" ELSE "FailedPrecondition")
Covered == Done => \A proto \in {"sdc","nvme"}:
    \E k \in DOMAIN Observed: Observed[k].protocol=proto /\ Match(Observed[k])
============================================================================
