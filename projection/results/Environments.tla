--------------- MODULE Environments ---------------
EnvironmentsSet == {
[name |-> "guarded", proto |-> "SDC", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "guarded", proto |-> "NVMe", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "late_gate", proto |-> "SDC", gate |-> TRUE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "late_gate", proto |-> "NVMe", gate |-> TRUE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "registry_epoch", proto |-> "SDC", gate |-> FALSE, trust |-> FALSE, regEpoch |-> TRUE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "registry_epoch", proto |-> "NVMe", gate |-> FALSE, trust |-> FALSE, regEpoch |-> TRUE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "trusted_system", proto |-> "SDC", gate |-> FALSE, trust |-> TRUE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "trusted_system", proto |-> "NVMe", gate |-> FALSE, trust |-> TRUE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> FALSE],
[name |-> "exclusive_C_A", proto |-> "SDC", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> TRUE, noDelete |-> FALSE],
[name |-> "exclusive_C_A", proto |-> "NVMe", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> TRUE, noDelete |-> FALSE],
[name |-> "pin_A_S", proto |-> "SDC", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> TRUE],
[name |-> "pin_A_S", proto |-> "NVMe", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> FALSE, noDelete |-> TRUE],
[name |-> "both_leases", proto |-> "SDC", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> TRUE, noDelete |-> TRUE],
[name |-> "both_leases", proto |-> "NVMe", gate |-> FALSE, trust |-> FALSE, regEpoch |-> FALSE, exclusive |-> TRUE, noDelete |-> TRUE],
[name |-> "trusted_plus_leases", proto |-> "SDC", gate |-> FALSE, trust |-> TRUE, regEpoch |-> FALSE, exclusive |-> TRUE, noDelete |-> TRUE],
[name |-> "trusted_plus_leases", proto |-> "NVMe", gate |-> FALSE, trust |-> TRUE, regEpoch |-> FALSE, exclusive |-> TRUE, noDelete |-> TRUE]
}
===================================================
