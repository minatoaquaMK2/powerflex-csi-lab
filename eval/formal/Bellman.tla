---------------------------- MODULE Bellman ----------------------------
EXTENDS Naturals, Sequences, Json
\* Explore every permitted next observation in a compiled decision DAG.
\* Python verifies that these edges exhaust all actions in the business model.
VARIABLE i
Table == JsonDeserialize("dag.json")
Rows == Table.nodes
R == Rows[i]
Child(a,j) == Rows[a.children[j]]
RECURSIVE Sum(_, _)
Sum(a,n) == IF n=0 THEN 0 ELSE Child(a,n).total + Sum(a,n-1)
RECURSIVE Weight(_, _)
Weight(a,n) == IF n=0 THEN 0 ELSE Child(a,n).mass + Weight(a,n-1)
Init == i=1
Next == \/ i'=i
        \/ \E k \in DOMAIN R.options:
              \E j \in DOMAIN R.options[k].children: i'=R.options[k].children[j]
Bellman ==
    /\ R.mass>0
    /\ IF R.stop
       THEN R.total=0 /\ R.worst=0 /\ Len(R.options)=0
       ELSE /\ \E k \in DOMAIN R.options: R.options[k].total=R.total
            /\ \E k \in DOMAIN R.options: R.options[k].worst=R.worst
            /\ \A k \in DOMAIN R.options:
                  LET a == R.options[k]
                      c == Table.prices[a.q]
                  IN /\ a.total>=R.total /\ a.worst>=R.worst
                     /\ Weight(a,Len(a.children))=R.mass
                     /\ a.total=R.mass*c+Sum(a,Len(a.children))
                     /\ \E j \in DOMAIN a.children: a.worst=c+Child(a,j).worst
                     /\ \A j \in DOMAIN a.children:
                            /\ a.worst>=c+Child(a,j).worst
                            /\ Child(a,j).depth=R.depth+1
=============================================================================
