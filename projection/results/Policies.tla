---------------- MODULE Policies ----------------
Plans == {
[label |-> "guarded",proto |-> "SDC",kept |-> {"C.resolve","C.commit","C.receipt","C.install","A.guid","A.status","A.map"}],
[label |-> "late_gate",proto |-> "SDC",kept |-> {"C.resolve","C.commit","C.receipt","C.install","C.tail","A.guid","A.status","A.map"}],
[label |-> "churn",proto |-> "SDC",kept |-> {"C.resolve","C.commit","C.receipt","C.install","C.check","C.tail","A.guid","A.status","A.publisher","A.map"}],
[label |-> "guarded",proto |-> "NVMe",kept |-> {"C.resolve","C.commit","C.receipt","C.install","A.guid","A.status","A.map","S.discovery","S.exists","S.registry"}],
[label |-> "late_gate",proto |-> "NVMe",kept |-> {"C.resolve","C.commit","C.receipt","C.install","C.tail","A.guid","A.status","A.map","S.discovery","S.exists","S.registry"}],
[label |-> "churn",proto |-> "NVMe",kept |-> {"C.resolve","C.commit","C.receipt","C.install","C.check","C.tail","A.guid","A.status","A.publisher","A.map","S.discovery","S.exists","S.registry","S.connect"}]
}
=================================================
