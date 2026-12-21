------------------------------ MODULE Revisions ---------------------------
Choices == {
[proto |-> "SDC",profile |-> "pool_fault",reads |-> {"A.guid","A.publisher","A.status","C.check","C.install","C.poolName","C.receipt","C.resolve","C.tail"}],
[proto |-> "NVMe",profile |-> "pool_fault",reads |-> {"A.guid","A.publisher","A.status","C.check","C.install","C.poolName","C.receipt","C.resolve","C.tail","S.connect","S.discovery","S.exists","S.registry"}],
[proto |-> "SDC",profile |-> "exact_slots",reads |-> {"A.guid","A.publisher","A.status","C.check","C.install","C.poolName","C.receipt","C.resolve","C.tail"}],
[proto |-> "NVMe",profile |-> "exact_slots",reads |-> {"A.byName","A.guid","A.publisher","A.status","C.check","C.install","C.poolName","C.receipt","C.resolve","C.tail","S.connect","S.discovery","S.exists","S.registry"}]
}
===========================================================================
