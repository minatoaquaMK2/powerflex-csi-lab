--------------------------- MODULE OrdinalBound ---------------------------
EXTENDS Naturals, FiniteSets, Sensitivity

\* Each group indexes the GETs of one (CSI method, HTTP path) on a
\* successful original run. A distinguishing original response at ordinal
\* j forces the successful run to reach at least j reads in that group.
\* Otherwise its transcript and effect sequence agree in both worlds.
VARIABLES problem, chosen
Init == /\ problem \in Measurements
        /\ chosen \in SUBSET problem.sites
Next == UNCHANGED <<problem,chosen>>
Satisfied == \A w \in problem.requirements :
                Cardinality(chosen \cap w.group) >= w.ordinal
Admissible == /\ problem.witness \subseteq problem.sites
              /\ \A w \in problem.requirements :
                     Cardinality(problem.witness \cap w.group) >= w.ordinal
              /\ (Satisfied => Cardinality(chosen) >= Cardinality(problem.witness))
============================================================================
