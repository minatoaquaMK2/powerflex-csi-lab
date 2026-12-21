--------------------------- MODULE FeedbackBound ---------------------------
EXTENDS Naturals, FiniteSets, Policies, Revisions

\* Inherit the churn constraints. A late reverse name failure is observable
\* in the returned CSI volume. Under exact replay of the two ordered host
\* reads, a name-phase outage is observable in the decision to map.
VARIABLES q, level, retained
Init == /\ q \in {b \in Bounds : b.profile="churn"}
        /\ level \in {"pool_fault","exact_slots"}
        /\ retained \in SUBSET q.reads
Next == UNCHANGED <<q,level,retained>>
Needs == {"C.poolName"} \cup
         (IF level="exact_slots" /\ q.proto="NVMe" THEN {"A.byName"} ELSE {})
Facts(site,world) ==
   CASE site="C.poolName" /\ world="C.poolName" -> "emptyName"
     [] site="A.byName" /\ world="A.byName" -> "503"
     [] OTHER -> "normal"
Covers(r) == /\ \A c \in q.cuts : r \cap c # {}
             /\ \A changed \in Needs : \E site \in r :
                     Facts(site,"normal") # Facts(site,changed)
Candidate == CHOOSE t \in Choices : t.proto=q.proto /\ t.profile=level
Opt == /\ Candidate \in Choices
       /\ Candidate.reads \subseteq q.reads
       /\ Covers(Candidate.reads)
       /\ (Covers(retained) => Cardinality(retained) >= Cardinality(Candidate.reads))
============================================================================
