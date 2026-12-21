------------------------------- MODULE Lookup -------------------------------
EXTENDS Naturals
CONSTANT Policy
VARIABLES dir, key, readable, phase, cached, answer
vars == <<dir, key, readable, phase, cached, answer>>
Keys == {"a", "b", "noncanonical"}
Paths == {"missing", "broken", "disk1", "disk2"}
Target(d, k) == d[k]
SDK(d,k,r) == IF ~r \/ d[k]="missing" THEN "Unavailable"
              ELSE IF d[k]="broken" THEN "emptyPath" ELSE d[k]
Fast(d,k,r) ==
    IF k="noncanonical" \/ ~r THEN SDK(d,k,r)
    ELSE IF Target(d,k) \in {"disk1","disk2"} THEN Target(d,k)
    ELSE IF Policy="dropBroken" THEN "Unavailable" ELSE SDK(d,k,r)
Init == /\ dir \in [Keys -> Paths] /\ key \in Keys /\ readable \in BOOLEAN
        /\ phase = "start" /\ cached = "none" /\ answer = "none"
Read == /\ phase \in {"start","retry"}
        /\ answer' = IF Policy="memoize" /\ cached \in {"disk1","disk2"}
                     THEN cached ELSE Fast(dir,key,readable)
        /\ phase' = "returned" /\ UNCHANGED <<dir, key, readable, cached>>
Change == /\ phase = "returned"
          /\ dir' \in [Keys -> Paths] /\ readable' \in BOOLEAN
          /\ cached' = answer /\ phase' = "retry" /\ answer' = "none"
          /\ UNCHANGED key
Next == Read \/ Change
Equivalent == phase = "returned" => answer = SDK(dir,key,readable)
=============================================================================
