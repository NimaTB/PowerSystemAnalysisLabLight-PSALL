"""
solver_state.py

Single source of truth snapshot of ISO solution.
"""

import numpy as np


class SolverState:
    """
    Immutable snapshot of ISO solution for a given hour or market run.
    """

    def __init__(
        self,
        case,
        solver=None,
        status="OK",
        pg=None,
        pd=None,
        va=None,
        lmps=None,
        flows=None,
        mu_plus=None,
        mu_minus=None,
        cleared_demand=None,
        curtailment=None,
        generator_offers=None,
        demand_bids=None,
    ):
        self.case   = case
        self.solver = solver
        self.status = status

        # --------------------------------------------------
        # FROZEN SOLVER OUTPUTS
        # --------------------------------------------------

        self._pg      = pg
        self._pd      = pd
        self._va      = va
        self._lmps    = lmps
        self._flows   = flows
        self._mu_plus  = mu_plus
        self._mu_minus = mu_minus

        # Elastic demand results — set explicitly or read from solver.
        # Not all solvers produce these (SCEDSolver doesn't, only
        # SCEDEconSolver does), so the fallback is {} rather than an error.
        self._cleared_demand = cleared_demand
        self._curtailment    = curtailment

        # --------------------------------------------------
        # MARKET INPUTS  (stored as plain attributes, not lazy
        # properties, because they are INPUTS to the solve, not
        # outputs computed by the solver)
        # --------------------------------------------------

        # { bus_id -> [(mw, price), ...] } that were active this period
        self.generator_offers = generator_offers or {}

        # { bus_id -> [(mw, price), ...] } that were active this period
        self.demand_bids = demand_bids or {}

    # ======================================================
    # GENERATION
    # ======================================================

    @property
    def pg(self):
        if self._pg is not None:
            return self._pg
        if self.solver is not None:
            return {bus_id: bus.pg for bus_id, bus in self.case.buses.items()}
        return {}

    # ======================================================
    # LOAD
    # ======================================================

    @property
    def pd(self):
        if self._pd is not None:
            return self._pd
        if self.solver is not None:
            return {bus_id: bus.pd for bus_id, bus in self.case.buses.items()}
        return {}

    # ======================================================
    # BUS VOLTAGE ANGLES
    # ======================================================

    @property
    def va(self):
        if self._va is not None:
            return self._va
        if self.solver is not None:
            return {bus_id: bus.va for bus_id, bus in self.case.buses.items()}
        return {}

    # ======================================================
    # LMPs
    # ======================================================

    @property
    def lmps(self):
        if self._lmps is not None:
            return self._lmps
        if self.solver is not None:
            return getattr(self.solver, "lmps", {})
        return {}

    # ======================================================
    # LINE FLOWS
    # ======================================================

    @property
    def flows(self):
        if self._flows is not None:
            return self._flows
        if self.solver is not None:
            return getattr(self.solver, "flows", {})
        return {}

    # ======================================================
    # BRANCH FLOW DUALS
    # ======================================================

    @property
    def mu_plus(self):
        if self._mu_plus is not None:
            return self._mu_plus
        if self.solver is not None:
            return getattr(self.solver, "mu_plus", {})
        return {}

    @property
    def mu_minus(self):
        if self._mu_minus is not None:
            return self._mu_minus
        if self.solver is not None:
            return getattr(self.solver, "mu_minus", {})
        return {}

    # ======================================================
    # ELASTIC DEMAND RESULTS
    # ======================================================
    #
    # cleared_demand : { bus_id -> cleared MW }
    #     How much demand actually cleared at each elastic load bus.
    #     For inelastic buses (no bid registered), the bus is absent
    #     from this dict -- use bus.pd for those instead.
    #
    # curtailment : { bus_id -> uncleard MW }
    #     bid_total_mw - cleared_demand[bus_id] per elastic bus.
    #     Zero means all bid demand cleared; positive means some
    #     demand was curtailed because LMP exceeded bid price.
    #

    @property
    def cleared_demand(self):
        if self._cleared_demand is not None:
            return self._cleared_demand
        if self.solver is not None:
            return getattr(self.solver, "cleared_demand", {})
        return {}

    @property
    def curtailment(self):
        if self._curtailment is not None:
            return self._curtailment
        if self.solver is not None:
            return getattr(self.solver, "curtailment", {})
        return {}

    # ======================================================
    # NET INJECTIONS
    # ======================================================

    @property
    def injections(self):
        return {
            bus_id: self.pg.get(bus_id, 0.0) - self.pd.get(bus_id, 0.0)
            for bus_id in self.case.buses
        }

    # ======================================================
    # NETWORK HELPERS
    # ======================================================

    def slack_bus(self):
        return self.case.slack_bus()

    # ======================================================
    # SUMMARY
    # ======================================================

    def summary(self):

        print("\n=== SOLVER STATE ===")
        print(f"Status: {self.status}")

        # --------------------------------------------------
        # Bus summary
        # --------------------------------------------------
        print("\nBUS RESULTS")
        print(f"{'Bus':<8}{'PG (MW)':>14}{'PD (MW)':>14}{'LMP':>14}")
        print("-" * 50)

        bus_ids = sorted(
            set(self.pg.keys())
            | set(self.pd.keys())
            | set(self.lmps.keys())
        )

        for bus in bus_ids:
            pg = self.pg.get(bus, 0.0)
            pd = self.pd.get(bus, 0.0)
            lmp = self.lmps.get(bus, 0.0)

            print(
                f"{bus:<8}"
                f"{pg:>14.4f}"
                f"{pd:>14.4f}"
                f"{lmp:>14.4f}"
            )

        # --------------------------------------------------
        # Flows
        # --------------------------------------------------
        print("\nFLOWS")
        print(f"{'Line':<12}{'Flow':>14}")
        print("-" * 26)

        for k, v in self.flows.items():
            print(f"{str(k):<12}{v:>14.4f}")

        # --------------------------------------------------
        # Elastic demand
        # --------------------------------------------------
        if self.cleared_demand:
            print("\nCLEARED DEMAND")
            print(f"{'Bus':<8}{'Cleared':>14}{'Curtailed':>14}")
            print("-" * 36)

            for k, v in self.cleared_demand.items():
                curt = self.curtailment.get(k, 0.0)
                print(f"{k:<8}{v:>14.4f}{curt:>14.4f}")

