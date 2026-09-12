from core_power_system.utils.raw_parser import RawParser
from core_power_system.solvers.dcpf_solver import DCPFSolver
from core_power_system.solvers.dcopf_solver import DCOPFSolver
# case = RawParser.load(r"../cases/IEEE 118 Bus.RAW")
case = RawParser.load(r"../cases/Hawaii40_20231026.RAW")


# ======================================
# ASSIGN GENERATION COST ...
# ======================================
# generator_indices = []
idx = 1
case.buses[idx].cost_c1 = 30
case.buses[idx].cost_c2 = 0.05
case.buses[idx].startup_cost = 500.0
case.buses[idx].shutdown_cost = 100.0



# ======================================


dcpf = DCPFSolver(case=case)

dcpf.solve()
dcpf.summary()


# ======================================
# ASSIGN GENERATION COST ...
# ======================================

# ======================================
# CHECK BRANCH VALUES ...
# ======================================
# br_num = 178
#
#
# fbus = case.branches[br_num].from_bus
# tbus = case.branches[br_num].to_bus
#
# r = case.branches[br_num].r
# x = case.branches[br_num].x
# weight = case.branches[br_num].weight
#
# fmax = case.branches[br_num].flow_max
# fmin = case.branches[br_num].flow_min
# ratea = case.branches[br_num].rateA
#
# tap = case.branches[br_num].tap
# shift = case.branches[br_num].shift
# ======================================



dcopf = DCOPFSolver(case=case)


dcopf.solve()
dcopf.summary()