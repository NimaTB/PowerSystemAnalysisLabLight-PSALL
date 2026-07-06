# scuc_solver.py
"""
Security Constrained Unit Commitment (SCUC)

24-hour horizon, binary commitment, startup costs.
Post-solve: production cost, revenue, profit, uplift accounting.

Integrates with PowerSystemCase and ISOSystem.
"""

import cvxpy as cp
import numpy as np


class SCUCSolver:

    def __init__(self, case, horizon=24, load_matrix=None):
        """
        Parameters
        ----------
        case : PowerSystemCase
        horizon : int
            Number of hours in the commitment horizon.
        load_matrix : dict, optional
            { bus_id -> np.array(horizon,) } giving each bus's load
            (MW) at every hour of the horizon, e.g. as returned by
            CaseProfile.da_load_matrix(). If None, falls back to a
            FLAT horizon using each bus's current bus.pd for every
            hour (today's behavior, unchanged) -- so SCUCSolver
            remains usable standalone, without a CaseProfile.

        Notes
        -----
        SCUC does NOT consume generator offer blocks or demand bid
        blocks (see SCEDEconSolver for that) -- it stays on the
        existing bus.cost_c1 / bus.cost_c2 quadratic cost model.
        SCUC is a commitment/scheduling problem (which units are on,
        with startup costs and a rough hourly dispatch), not a
        market_old-clearing problem, so block-level offer/bid granularity
        isn't needed here.
        """

        self.case = case
        self.T    = horizon

        self.load_matrix = self._resolve_load_matrix(load_matrix)

        # ------------------------------------------------
        # SOLVER STATUS
        # ------------------------------------------------

        self.status    = None
        self.objective = None

        self.generators = []
        self.hours      = list(range(horizon))

        # ------------------------------------------------
        # COMMITMENT SCHEDULE  { bus_id -> np.array(T,) }
        # ------------------------------------------------

        self.pg         = {}
        self.commitment = {}
        self.startup    = {}
        self.shutdown   = {}

        self.total_cost = 0.0

        # ------------------------------------------------
        # ECONOMICS  { bus_id -> float }
        # ------------------------------------------------

        self.production_cost   = {}
        self.startup_cost      = {}
        self.shutdown_cost     = {}
        self.gen_total_cost    = {}

        self.energy_revenue    = {}
        self.reserve_revenue   = {}
        self.total_revenue     = {}

        self.profit = {}
        self.uplift = {}

        # ------------------------------------------------
        # MARKET PRICES  { bus_id -> float }
        # ------------------------------------------------

        self.lmps           = {}
        self.reserve_prices = {}

        # ------------------------------------------------
        # RELIABILITY
        # ------------------------------------------------

        self.unserved_energy  = 0.0
        self.reserve_shortage = 0.0

        self.production_cost_total = 0.0
        self.startup_cost_total    = 0.0
        self.shutdown_cost_total   = 0.0
        self.reserve_cost          = 0.0

    # =====================================================
    # LOAD MATRIX RESOLUTION
    # =====================================================

    def _resolve_load_matrix(self, load_matrix):
        """
        Validate a provided load_matrix, or build a flat fallback
        (every hour = current bus.pd) if none was given.
        """

        if load_matrix is None:

            return {
                bus.bus_id: np.full(self.T, bus.pd)
                for bus in self.case.buses.values()
            }

        resolved = {}

        for bus in self.case.buses.values():

            if bus.bus_id not in load_matrix:
                raise ValueError(
                    f"load_matrix is missing bus_id={bus.bus_id} "
                    f"(present in case.buses but not in load_matrix)."
                )

            arr = np.asarray(load_matrix[bus.bus_id], dtype=float)

            if arr.shape != (self.T,):
                raise ValueError(
                    f"load_matrix for bus {bus.bus_id} must have "
                    f"shape ({self.T},), got {arr.shape}"
                )

            resolved[bus.bus_id] = arr

        return resolved

    # =====================================================
    # SOLVE
    # =====================================================

    def solve(self):

        generators = [
            bus for bus in self.case.buses.values()
            if bus.pg_max > 0
        ]

        self.generators = generators

        ng = len(generators)

        # ------------------------------------------------
        # VARIABLES
        # ------------------------------------------------

        pg       = cp.Variable((ng, self.T))
        u        = cp.Variable((ng, self.T), boolean=True)
        startup  = cp.Variable((ng, self.T), boolean=True)
        shutdown = cp.Variable((ng, self.T), boolean=True)

        constraints = []

        # ------------------------------------------------
        # GENERATOR LIMITS
        # ------------------------------------------------

        for g, bus in enumerate(generators):
            constraints += [
                pg[g, :] >= bus.pg_min * u[g, :],
                pg[g, :] <= bus.pg_max * u[g, :],
            ]

        # ------------------------------------------------
        # STARTUP / SHUTDOWN LOGIC
        # ------------------------------------------------

        for g in range(ng):

            # t = 0: assume unit was off before horizon
            constraints += [
                startup[g,  0] >= u[g, 0],
                shutdown[g, 0] >= 0,
            ]

            for t in range(1, self.T):
                constraints += [
                    startup[g,  t] >= u[g, t] - u[g, t - 1],
                    shutdown[g, t] >= u[g, t - 1] - u[g, t],
                    startup[g,  t] + shutdown[g, t] <= 1,
                ]

        # ------------------------------------------------
        # POWER BALANCE  (per-hour total load, from load_matrix)
        # ------------------------------------------------
        #
        # total_load_per_hour[t] = sum over all buses of
        # self.load_matrix[bus_id][t] -- i.e. the system-wide load
        # at hour t, varying hour-to-hour according to whatever
        # shape was supplied (e.g. CaseProfile.da_load_matrix()).
        #
        # This replaces the old:
        #     total_load = sum(bus.pd for bus in case.buses.values())
        #     load_profile = np.ones(self.T)
        # which used a SINGLE total_load value broadcast flat across
        # every hour, ignoring any hourly load shape entirely.
        #

        total_load_per_hour = np.sum(
            np.vstack(list(self.load_matrix.values())),
            axis=0,
        )   # shape (T,)

        for t in range(self.T):
            constraints += [
                cp.sum(pg[:, t]) == total_load_per_hour[t]
            ]

        # ------------------------------------------------
        # OBJECTIVE
        # ------------------------------------------------

        energy_cost   = 0
        startup_cost  = 0
        shutdown_cost = 0

        for g, bus in enumerate(generators):

            c1 = getattr(bus, "cost_c1",      20.0)
            c2 = getattr(bus, "cost_c2",       0.0)
            su = getattr(bus, "startup_cost", 1000.0)
            sd = getattr(bus, "shutdown_cost",   0.0)

            energy_cost   += c1 * cp.sum(pg[g, :]) + c2 * cp.sum_squares(pg[g, :])
            startup_cost  += su * cp.sum(startup[g,  :])
            shutdown_cost += sd * cp.sum(shutdown[g, :])

        problem = cp.Problem(
            cp.Minimize(energy_cost + startup_cost + shutdown_cost),
            constraints,
        )

        problem.solve(solver=cp.ECOS_BB, verbose=False) #GLPK_MI ECOS_BB cp.CBC, cp.HIGHS

        self.status    = problem.status
        self.objective = float(problem.value) if problem.value is not None else None

        if pg.value is None:
            raise RuntimeError(f"SCUC failed with status: {self.status}")

        # ------------------------------------------------
        # STORE COMMITMENT SCHEDULES
        # ------------------------------------------------

        for g, bus in enumerate(generators):
            bid = bus.bus_id

            self.pg[bid]         = np.array(pg.value[g, :])
            self.commitment[bid] = np.array(u.value[g, :])
            self.startup[bid]    = np.array(startup.value[g, :])
            self.shutdown[bid]   = np.array(shutdown.value[g, :])

        self.total_cost = float(problem.value)

        # ------------------------------------------------
        # POST-SOLVE ECONOMICS
        # ------------------------------------------------

        self._compute_economics(generators)

        return self.status

    # =====================================================
    # ECONOMICS  (post-solve)
    # =====================================================

    def _compute_economics(self, generators):
        """
        Compute per-generator production cost, revenue,
        profit, and uplift over the full horizon.
        """

        total_production  = 0.0
        total_startup     = 0.0
        total_shutdown    = 0.0

        for bus in generators:

            bid = bus.bus_id

            c0 = getattr(bus, "cost_c0",        0.0)
            c1 = getattr(bus, "cost_c1",         0.0)
            c2 = getattr(bus, "cost_c2",         0.0)
            su = getattr(bus, "startup_cost",  1000.0)
            sd = getattr(bus, "shutdown_cost",    0.0)

            pg_sched  = self.pg[bid]
            u_sched   = self.commitment[bid]
            su_sched  = self.startup[bid]
            sd_sched  = self.shutdown[bid]

            production  = 0.0
            startup     = 0.0
            shutdown    = 0.0
            revenue     = 0.0

            for t in range(self.T):

                mw = float(pg_sched[t])

                production += (
                    c0 * float(u_sched[t])
                    + c1 * mw
                    + c2 * mw * mw
                )

                startup  += su * float(su_sched[t])
                shutdown += sd * float(sd_sched[t])

                # DA LMP revenue (if prices available)
                lmp = self.lmps.get(bid, 0.0)
                revenue += lmp * mw

            gen_cost = production + startup + shutdown
            gen_rev  = revenue  # reserve revenue can be added later

            self.production_cost[bid]  = production
            self.startup_cost[bid]     = startup
            self.shutdown_cost[bid]    = shutdown
            self.gen_total_cost[bid]   = gen_cost

            self.energy_revenue[bid]   = revenue
            self.reserve_revenue[bid]  = 0.0
            self.total_revenue[bid]    = gen_rev

            self.profit[bid] = gen_rev - gen_cost
            self.uplift[bid] = max(0.0, gen_cost - gen_rev)

            total_production += production
            total_startup    += startup
            total_shutdown   += shutdown

        self.production_cost_total = total_production
        self.startup_cost_total    = total_startup
        self.shutdown_cost_total   = total_shutdown