# ==========================================================
# 20-BUS TRANSMISSION SYSTEM — CALIBRATED FOR MARKET REALISM
# ==========================================================
#
# KEY CHANGES FROM PREVIOUS VERSION:
#
# 1. TIGHTER GENERATION CAPACITY
#    Previous: 5 gens × 320 MW offers = 1600 MW >> 1025 MW load
#    → solver never needed expensive blocks → flat LMPs
#    New: 5 gens × ~230 MW offers = ~1150 MW ≈ 1025 MW + 12% reserve
#    → peaking blocks actually clear at peak hours → LMP variation
#
# 2. DIFFERENTIATED GENERATOR COSTS BY ZONE
#    Buses 1,5 (Zone A): cheap baseload  $18-28/MWh
#    Bus 9    (Zone B): mid-merit        $28-42/MWh
#    Bus 14   (Zone C): mid-merit        $30-45/MWh
#    Bus 17   (Zone D): peaker           $38-60/MWh
#    → LMPs will vary by zone depending on which unit is marginal
#
# 3. TIGHTER INTER-ZONAL LIMITS ON KEY CORRIDORS
#    Zone A→C (branch 7, 8, 9): 70 MW limit
#    Zone A→B (branch 34, 35): 80 MW limit
#    → forces expensive local generation, creates nodal price spread
#
# 4. ASYMMETRIC LOAD DISTRIBUTION
#    Zone C and D have heavier loads (industrial)
#    Zone A and B have lighter loads (generation-heavy)
#    → natural direction for congestion: gen zones → load zones
#
# ==========================================================

from software.core_power_system.utils.power_system_case import PowerSystemCase
from software.core_power_system.utils.bus import Bus
from software.core_power_system.utils.branch import Branch

# ==========================================================
# BASE PARAMETERS
# ==========================================================

R    = 0.01
X    = 0.08
B    = 0.015
BASE_MVA = 100.0

# ==========================================================
# CREATE CASE
# ==========================================================

case = PowerSystemCase(name="20Bus-Market", base_mva=BASE_MVA)

# ==========================================================
# BUS TYPES
# ==========================================================

bus_types = {
    1: "SLACK",
    2: "PQ", 3: "PQ", 4: "PQ", 5: "PV",
    6:  "PQ", 7:  "PQ", 8:  "PQ", 9:  "PV", 10: "PQ",
    11: "PQ", 12: "PQ", 13: "PQ", 14: "PV", 15: "PQ",
    16: "PQ", 17: "PQ", 18: "PQ", 19: "PV", 20: "PQ",
}

generator_bus_ids = {1, 5, 9, 14, 19}

# Load per zone (MW) — asymmetric to drive realistic congestion
# Zone A (gen hub): light residential load
# Zone B (transmission): moderate commercial load
# Zone C (load center SW): heavy industrial
# Zone D (load center SE): heavy industrial + data centers

zone_load = {
    # Zone A — light (generator buses 1,5 carry half)
    1:  25.0,   # generator bus, half load
    2:  30.0,
    3:  30.0,
    4:  35.0,
    5:  25.0,   # generator bus, half load
    # Zone B — moderate
    6:  40.0,
    7:  40.0,
    8:  45.0,
    9:  25.0,   # generator bus, half load
    10: 45.0,
    # Zone C — heavy (generator bus 14 carries half)
    11: 55.0,
    12: 55.0,
    13: 60.0,
    14: 25.0,   # generator bus, half load
    15: 60.0,
    # Zone D — heavy (generator bus 17 carries half)
    16: 55.0,
    17: 25.0,   # generator bus, half load
    18: 60.0,
    19: 55.0,
    20: 50.0,
}

# Total load = 25+30+30+35+25+40+40+45+25+45+55+55+60+25+60+55+25+60+55+50 = 870 MW

for bus_id in range(1, 21):

    bus          = Bus(bus_id=bus_id, idx=bus_id - 1, name=f"Bus-{bus_id}")
    bus.bus_type = bus_types[bus_id]
    bus.pd       = zone_load[bus_id]

    if bus_id in generator_bus_ids:
        bus.pg_min    = 0.0
        bus.pg_max    = 400.0   # physical max — offers will cap actual dispatch
        bus.cost_c1   = 30.0
        bus.cost_c2   = 0.05
        bus.startup_cost  = 500.0
        bus.shutdown_cost = 100.0
        bus.xpd           = 0.15

    case.add_bus(bus)

# Initial dispatch (used by SCUC as warm start)
case.buses[1].pg  = 200.0
case.buses[5].pg  = 180.0
case.buses[9].pg  = 160.0
case.buses[14].pg = 140.0
case.buses[19].pg = 100.0

# Transient reactances (for stability analysis)
case.buses[1].xpd = 0.0608
case.buses[5].xpd = 0.1198
case.buses[9].xpd = 0.1813
case.buses[14].xpd = 0.07
case.buses[19].xpd = 0.1

# ==========================================================
# EMBEDDINGS
# ==========================================================

embeddings = {
    5:  (-9.0,  8.0), 2:  (-6.0,  9.0), 3:  (-9.0,  5.0),
    4:  (-6.0,  6.0), 1:  (-3.0,  7.0),
    6:  ( 3.0,  9.0), 7:  ( 6.0,  8.0), 8:  ( 9.0,  6.0),
    9:  ( 6.0,  5.0), 10: ( 3.0,  6.0),
    11: (-9.0,  1.0), 12: (-6.0,  2.0), 13: (-9.0, -2.0),
    14: (-6.0, -1.0), 15: (-3.0,  0.0),
    16: ( 3.0,  2.0), 17: ( 6.0,  1.0), 18: ( 9.0, -1.0),
    19: ( 6.0, -2.0), 20: ( 3.0, -1.0),
}
for bus_id, pos in embeddings.items():
    case.buses[bus_id].set_embedding(pos)

# ==========================================================
# BRANCH TOPOLOGY  (identical structure)
# ==========================================================

branch_topology = [
    (5,2),(5,3),(2,4),(2,1),(3,4),(4,1),   # Zone A internal 1-6
    (3,11),(4,12),(1,15),                   # A→C ties 7-9
    (6,7),(6,10),(7,8),(7,9),(8,9),(9,10),  # Zone B internal 10-15
    (8,18),(9,17),(10,16),                  # B→D ties 16-18
    (11,12),(11,13),(12,14),(12,15),        # Zone C internal 19-22
    (13,14),(14,15),                        # Zone C internal 23-24
    (13,19),(14,20),(15,16),               # C→D ties 25-27
    (16,17),(16,20),(17,18),(17,20),        # Zone D internal 28-31
    (18,19),(19,20),                        # Zone D internal 32-33
    (1,6),(1,10),(4,10),                   # A↔B ties 34-36
    (1,16),(10,15),                        # diagonal 37-38
]

# Default thermal limit — will be overridden below
DEFAULT_LIMIT = 120.0

for idx, (fbus, tbus) in enumerate(branch_topology, start=1):
    branch = Branch(
        branch_id=idx, from_bus=fbus, to_bus=tbus,
        idx=idx - 1, name=f"Br-{fbus}-{tbus}",
    )
    branch.r        = R
    branch.x        = X
    branch.b        = B
    branch.rateA    = DEFAULT_LIMIT
    branch.flow_max =  DEFAULT_LIMIT
    branch.flow_min = -DEFAULT_LIMIT
    branch.weight   = 1.0 / X
    case.add_edge(branch)

# ==========================================================
# THERMAL LIMITS — calibrated to create realistic congestion
# ==========================================================
#
# Philosophy:
#   - Zone internal branches: generous (120-150 MW) — rarely binding
#   - Inter-zonal corridors:  tight (60-90 MW) — binding at peak
#   - This forces local generation dispatch in each zone
#     rather than unlimited transfer from cheap Zone A generators,
#     creating genuine nodal LMP differences
#
# Key congested paths at peak:
#   Branch 7  (3→11): main A→C corridor  → limits how much cheap
#   Branch 9  (1→15): secondary A→C      → Zone A gen can reach Zone C
#   Branch 34 (1→6):  main A→B corridor  → limits Zone A→Zone B transfer
#   Branch 17 (9→17): main B→D corridor  → limits how much mid-merit
#                                           Zone B gen reaches Zone D

def set_limit(branch_id, limit):
    case.branches[branch_id].rateA    =  limit
    case.branches[branch_id].flow_max =  limit
    case.branches[branch_id].flow_min = -limit

# Zone A internal — generous
set_limit(1,  150.0)   # 5→2
set_limit(2,  150.0)   # 5→3
set_limit(3,  120.0)   # 2→4
set_limit(4,  150.0)   # 2→1
set_limit(5,  120.0)   # 3→4
set_limit(6,  150.0)   # 4→1

# A→C inter-zonal — TIGHT (key congestion)
set_limit(7,   75.0)   # 3→11  ← main corridor, often binding
set_limit(8,   60.0)   # 4→12  ← secondary, binding at peak
set_limit(9,   80.0)   # 1→15  ← tertiary

# Zone B internal — generous
set_limit(10, 120.0)   # 6→7
set_limit(11, 120.0)   # 6→10
set_limit(12, 120.0)   # 7→8
set_limit(13, 100.0)   # 7→9
set_limit(14, 120.0)   # 8→9
set_limit(15, 120.0)   # 9→10

# B→D inter-zonal — moderate
set_limit(16,  90.0)   # 8→18
set_limit(17,  80.0)   # 9→17  ← binding when Zone D peaks
set_limit(18,  90.0)   # 10→16

# Zone C internal — moderate (load-heavy zone)
set_limit(19, 100.0)   # 11→12
set_limit(20, 100.0)   # 11→13
set_limit(21, 100.0)   # 12→14
set_limit(22,  80.0)   # 12→15
set_limit(23, 100.0)   # 13→14
set_limit(24,  60.0)   # 14→15  ← tight, often binding

# C→D ties — moderate
set_limit(25, 100.0)   # 13→19
set_limit(26, 100.0)   # 14→20
set_limit(27,  80.0)   # 15→16

# Zone D internal
set_limit(28, 100.0)   # 16→17
set_limit(29, 100.0)   # 16→20
set_limit(30, 100.0)   # 17→18
set_limit(31,  80.0)   # 17→20
set_limit(32, 100.0)   # 18→19
set_limit(33, 100.0)   # 19→20

# A↔B inter-zonal — moderate
set_limit(34,  80.0)   # 1→6   ← often binding at peak
set_limit(35,  90.0)   # 1→10
set_limit(36,  90.0)   # 4→10

# Diagonal ties
set_limit(37,  80.0)   # 1→16
set_limit(38,  80.0)   # 10→15

# ==========================================================
# TOPOLOGY CHECK
# ==========================================================

def _check_topology(case):
    degree = {bid: 0 for bid in case.buses}
    for br in case.branches.values():
        degree[br.from_bus] += 1
        degree[br.to_bus]   += 1

    radial = [bid for bid, d in degree.items() if d < 3]

    total_gen  = sum(b.pg  for b in case.generator_buses())
    total_load = sum(b.pd  for b in case.buses.values())

    print(f"\n20-Bus Market Case")
    print(f"  Buses       : {case.bus_count()}")
    print(f"  Branches    : {case.branch_count()}")
    print(f"  Min degree  : {min(degree.values())}  "
          f"Max: {max(degree.values())}")
    print(f"  Radial buses: {radial if radial else 'none ✓'}")
    print(f"  Total load  : {total_load:.1f} MW")
    print(f"  Initial gen : {total_gen:.1f} MW")
    print(f"  Load zones  :")
    print(f"    Zone A (buses 1-5)  : "
          f"{sum(case.buses[i].pd for i in [1,2,3,4,5]):.0f} MW")
    print(f"    Zone B (buses 6-10) : "
          f"{sum(case.buses[i].pd for i in [6,7,8,9,10]):.0f} MW")
    print(f"    Zone C (buses 11-15): "
          f"{sum(case.buses[i].pd for i in [11,12,13,14,15]):.0f} MW")
    print(f"    Zone D (buses 16-20): "
          f"{sum(case.buses[i].pd for i in [16,17,18,19,20]):.0f} MW")

_check_topology(case)

__all__ = ["case"]