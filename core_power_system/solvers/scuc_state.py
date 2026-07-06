# scuc_state.py
"""
Snapshot of SCUC solver results.
Passed to ISOSystem, SettlementEngine, and market_old participants.
"""

import numpy as np


class SCUCState:

    def __init__(self, solver):

        # ------------------------------------------------
        # SOLVER INFO
        # ------------------------------------------------

        self.status    = solver.status
        self.objective = getattr(solver, "objective", None)
        self.hours     = getattr(solver, "hours",     [])
        self.generators = getattr(solver, "generators", [])

        # ------------------------------------------------
        # COMMITMENT SCHEDULES  { bus_id -> np.array(T,) }
        # ------------------------------------------------

        self.pg         = dict(solver.pg)
        self.commitment = dict(solver.commitment)
        self.startup    = dict(solver.startup)
        self.shutdown   = dict(solver.shutdown)

        self.total_cost = solver.total_cost

        # ------------------------------------------------
        # ECONOMICS  { bus_id -> float }
        # ------------------------------------------------

        self.production_cost  = dict(solver.production_cost)
        self.startup_cost     = dict(solver.startup_cost)
        self.shutdown_cost    = dict(solver.shutdown_cost)
        self.gen_total_cost   = dict(solver.gen_total_cost)

        self.energy_revenue   = dict(solver.energy_revenue)
        self.reserve_revenue  = dict(solver.reserve_revenue)
        self.total_revenue    = dict(solver.total_revenue)

        self.profit = dict(solver.profit)
        self.uplift = dict(solver.uplift)

        # aggregate cost totals
        self.production_cost_total = solver.production_cost_total
        self.startup_cost_total    = solver.startup_cost_total
        self.shutdown_cost_total   = solver.shutdown_cost_total
        self.reserve_cost          = getattr(solver, "reserve_cost", 0.0)

        # ------------------------------------------------
        # MARKET PRICES  { bus_id -> float }
        # ------------------------------------------------

        self.lmps           = dict(solver.lmps)
        self.reserve_prices = dict(solver.reserve_prices)

        # ------------------------------------------------
        # RELIABILITY
        # ------------------------------------------------

        self.unserved_energy  = solver.unserved_energy
        self.reserve_shortage = solver.reserve_shortage

    # =====================================================
    # SUMMARY
    # =====================================================

    def summary(self):

        print()
        print("=" * 70)
        print("SCUC RESULTS")
        print("=" * 70)
        print(f"Status          : {self.status}")
        print(f"Objective ($/h) : {self.objective:,.2f}" if self.objective else "Objective: N/A")
        print(f"Total Cost  ($) : {self.total_cost:,.2f}")
        print(f"  Production($) : {self.production_cost_total:,.2f}")
        print(f"  Startup   ($) : {self.startup_cost_total:,.2f}")
        print(f"  Shutdown  ($) : {self.shutdown_cost_total:,.2f}")

        print()
        print("GENERATOR SCHEDULES")
        print("-" * 70)

        for bus_id in sorted(self.pg):

            print()
            print(f"  Generator Bus {bus_id}")
            print(f"    Commitment : {np.round(self.commitment[bus_id]).astype(int).tolist()}")
            print(f"    Startup    : {np.round(self.startup[bus_id]).astype(int).tolist()}")
            print(f"    Shutdown   : {np.round(self.shutdown[bus_id]).astype(int).tolist()}")
            print(f"    Dispatch   : {np.round(self.pg[bus_id], 1).tolist()}")

        print()
        print("ECONOMICS PER GENERATOR")
        print("-" * 70)
        print(
            f"{'Bus':>5}"
            f"{'Prod($)':>12}"
            f"{'Start($)':>10}"
            f"{'Stop($)':>10}"
            f"{'Cost($)':>10}"
            f"{'Rev($)':>10}"
            f"{'Profit($)':>11}"
            f"{'Uplift($)':>11}"
        )
        print("-" * 70)

        for bus_id in sorted(self.gen_total_cost):
            print(
                f"{bus_id:5d}"
                f"{self.production_cost[bus_id]:12.2f}"
                f"{self.startup_cost[bus_id]:10.2f}"
                f"{self.shutdown_cost[bus_id]:10.2f}"
                f"{self.gen_total_cost[bus_id]:10.2f}"
                f"{self.total_revenue[bus_id]:10.2f}"
                f"{self.profit[bus_id]:11.2f}"
                f"{self.uplift[bus_id]:11.2f}"
            )

        if self.lmps:
            print()
            print("DA LMPs")
            print("-" * 70)
            for bus_id in sorted(self.lmps):
                print(f"  Bus {bus_id:2d} : {self.lmps[bus_id]:10.4f} $/MWh")

        print("=" * 70)