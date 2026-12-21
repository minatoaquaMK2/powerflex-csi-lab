------------------------------ MODULE ReadBound -------------------------------
EXTENDS Naturals, FiniteSets, Policies
\* Rows come from TLC's Epochs witnesses and the actual original / selected
\* HTTP traces. Every optional GET occurrence is a separate subset bit here.
VARIABLES problem, selected
Init == /\ problem \in Bounds
        /\ selected \in SUBSET problem.reads
Next == UNCHANGED <<problem,selected>>
Covers(r) == \A witness \in problem.cuts : witness \cap r # {}
Budget == /\ Cardinality(problem.writes) = 2
          /\ problem.candidate \subseteq problem.reads
          /\ Covers(problem.candidate)
          /\ Cardinality(problem.candidate \cup problem.writes) = problem.minimum
          /\ (Covers(selected) =>
                Cardinality(selected \cup problem.writes) >= problem.minimum)
===============================================================================
