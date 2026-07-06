"""
sced_solver.py

Real-Time Security Constrained Economic Dispatch (RT-SCED)
"""

import cvxpy as cp
import numpy as np

from core_power_system.utils.ptdf import PTDFCalculator
from core_power_system.utils.lodf import LODFCalculator


class SCEDSolver:

    def __init__(self, case, n1_security=True):

        self.case        = case
        self.n1_security = n1_security      # toggle N-1 constraints

        # ------------------------------------------------
        # RESULTS
        # ------------------------------------------------

        self.status    = None
        self.objective = None

        self.pg = None                      # np.array (ng,)

        self.dispatch          = {}         # bus_id    -> pg (MW)
        self.flows             = {}         # branch_id -> flow (MW)
        self.lmps              = {}         # bus_id    -> LMP ($/MWh)
        self.va                = {}         # bus_id    -> angle (rad)
        self.marginal_costs    = {}         # bus_id    -> MC ($/MWh)
        self.generator_revenue = {}         # bus_id    -> revenue ($/h)
        self.mu_plus           = {}         # branch_id -> dual upper
        self.mu_minus          = {}         # branch_id -> dual lower

        self.total_load       = 0.0
        self.total_generation = 0.0

        self._cont_line     = []
        self._cont_outage   = []
        self._cont_mu_plus  = np.array([])
        self._cont_mu_minus = np.array([])

        # ------------------------------------------------
        # MATRICES  (built once, reused across solves)
        # ------------------------------------------------

        self._PTDF = None
        self._LODF = None

    # =====================================================
    # BUILD MATRICES
    # =====================================================

    def build_matrices(self):
        """
        Pre-build PTDF and LODF once.
        Call explicitly or let solve() call it on first run.
        """

        print("Building PTDF...", end=" ")
        self._PTDF = PTDFCalculator(self.case).build()
        print(f"done. shape={self._PTDF.shape}")

        if self.n1_security:
            print("Building LODF...", end=" ")
            try:
                self._LODF = LODFCalculator(self.case).build()
                print(f"done. shape={self._LODF.shape}")
            except Exception as e:
                print(f"FAILED ({e}) — N-1 disabled.")
                self._LODF    = None
                self.n1_security = False

        self._validate_matrices()

    def _validate_matrices(self):
        """Catch NaN/Inf in PTDF/LODF before passing to solver."""

        for name, M in [("PTDF", self._PTDF), ("LODF", self._LODF)]:
            if M is None:
                continue
            if np.any(np.isnan(M)):
                raise ValueError(f"{name} contains NaN — check B-matrix / connectivity.")
            if np.any(np.isinf(M)):
                raise ValueError(f"{name} contains Inf — check for zero-reactance branches.")

    # =====================================================
    # SOLVE
    # =====================================================

    def solve(self, solver=cp.CLARABEL, verbose_on_fail=True):

        buses      = list(self.case.buses.values())
        branches   = list(self.case.branches.values())
        generators = self.case.generator_buses()

        nb = len(buses)
        ng = len(generators)
        m  = len(branches)

        # Build matrices if not already done
        if self._PTDF is None:
            self.build_matrices()

        PTDF = self._PTDF
        LODF = self._LODF

        # ------------------------------------------------
        # DECISION VARIABLES
        # ------------------------------------------------

        pg = cp.Variable(ng)

        # ------------------------------------------------
        # LOAD & GENERATOR MAPPING
        # ------------------------------------------------

        p_load = np.array([b.pd for b in buses])       # MW

        pgen_map = np.zeros((nb, ng))
        for g, bus in enumerate(generators):
            pgen_map[bus.idx, g] = 1.0

        total_load = float(np.sum(p_load))

        # ------------------------------------------------
        # NET INJECTIONS & FLOWS  (MW)
        # ------------------------------------------------

        inj        = pgen_map @ pg - p_load             # (nb,) MW
        flows_expr = PTDF @ inj                         # (m,)  MW

        # ------------------------------------------------
        # OBJECTIVE
        # ------------------------------------------------

        cost = cp.sum([
            bus.cost_c2 * cp.square(pg[g]) + bus.cost_c1 * pg[g]
            for g, bus in enumerate(generators)
        ])

        # ------------------------------------------------
        # CONSTRAINTS
        # ------------------------------------------------

        constraints = []

        # Power balance
        balance = (cp.sum(pg) == total_load)
        constraints.append(balance)

        # Generator limits
        for g, bus in enumerate(generators):
            constraints += [
                pg[g] >= bus.pg_min,
                pg[g] <= bus.pg_max,
            ]

        # Base-case flow limits
        flow_upper = []
        flow_lower = []

        for k, branch in enumerate(branches):
            c_up = flows_expr[k] <= branch.flow_max
            c_dn = flows_expr[k] >= branch.flow_min
            constraints += [c_up, c_dn]
            flow_upper.append(c_up)
            flow_lower.append(c_dn)

        # N-1 contingency constraints
        cont_up     = []
        cont_dn     = []
        cont_line   = []
        cont_outage = []

        if self.n1_security and LODF is not None:

            print(f"Adding N-1 constraints ({m}×{m-1} = {m*(m-1)} pairs)...",
                  end=" ")

            for outage in range(m):
                fk = flows_expr[outage]

                for line in range(m):
                    if line == outage:
                        continue

                    lodf_val  = float(LODF[line, outage])

                    # Skip near-zero LODF entries — no meaningful impact
                    if abs(lodf_val) < 1e-4:
                        continue

                    post_flow = flows_expr[line] + lodf_val * fk

                    c_up = post_flow <= branches[line].flow_max
                    c_dn = post_flow >= branches[line].flow_min

                    constraints += [c_up, c_dn]
                    cont_up.append(c_up)
                    cont_dn.append(c_dn)
                    cont_line.append(line)
                    cont_outage.append(outage)

            print(f"added {len(cont_up)} active pairs (|LODF| > 1e-4).")

        # ------------------------------------------------
        # SOLVE
        # ------------------------------------------------

        prob = cp.Problem(cp.Minimize(cost), constraints)

        prob.solve(solver=solver)

        # Retry with verbose if failed
        if prob.status not in ("optimal", "optimal_inaccurate") and verbose_on_fail:
            print(f"\nSolver returned '{prob.status}'. Retrying with verbose=True...\n")
            prob.solve(solver=solver, verbose=True)

        self.status    = prob.status
        self.objective = float(prob.value) if prob.value is not None else None

        if pg.value is None:
            raise RuntimeError(
                f"SCED infeasible (status={self.status}). "
                f"Check: (1) total_gen_max={sum(b.pg_max for b in generators):.1f} MW "
                f">= total_load={total_load:.1f} MW, "
                f"(2) flow limits not too tight."
            )

        # ------------------------------------------------
        # DISPATCH RESULTS
        # ------------------------------------------------

        self.pg = np.array(pg.value)

        for g, bus in enumerate(generators):
            bus.pg = float(self.pg[g])

        self.total_load       = total_load
        self.total_generation = float(np.sum(self.pg))

        self.dispatch = {
            bus.bus_id: float(self.pg[g])
            for g, bus in enumerate(generators)
        }

        # ------------------------------------------------
        # FLOW RESULTS
        # ------------------------------------------------

        injections  = np.array([bus.pg - bus.pd for bus in buses])
        flow_values = PTDF @ injections                 # MW

        for k, branch in enumerate(branches):
            branch.p_flow = float(flow_values[k])       # fixed: p_flow not flow
            branch.flow = float(flow_values[k])
            self.flows[branch.branch_id] = branch.p_flow

        # ------------------------------------------------
        # ANGLE RECOVERY  (radians stored in bus.va)
        # ------------------------------------------------

        try:
            B         = self.case.build_bbus_dc()
            slack_idx = self.case.slack_index()
            keep      = [i for i in range(nb) if i != slack_idx]

            theta_red = np.linalg.solve(
                B[np.ix_(keep, keep)],
                injections[keep] / self.case.base_mva,  # MW → pu
            )

            theta          = np.zeros(nb)
            theta[keep]    = theta_red

            # store radians — display converts to degrees in summary()
            self.case.update_bus_voltages(
                vm=np.ones(nb),
                va=theta,                               # radians, not degrees
            )

            self.va = {bus.bus_id: bus.va for bus in buses}

        except Exception as e:
            print(f"WARNING: angle recovery failed ({e})")
            self.va = {bus.bus_id: 0.0 for bus in buses}

        # ------------------------------------------------
        # DUAL VARIABLES
        # ------------------------------------------------

        try:
            lam = float(balance.dual_value)
        except Exception:
            lam = 0.0

        mu_plus  = np.zeros(m)
        mu_minus = np.zeros(m)

        for k in range(m):
            try:
                mu_plus[k]  = float(flow_upper[k].dual_value)
            except Exception:
                pass
            try:
                mu_minus[k] = float(flow_lower[k].dual_value)
            except Exception:
                pass

        nc            = len(cont_up)
        cont_mu_plus  = np.zeros(nc)
        cont_mu_minus = np.zeros(nc)

        for k in range(nc):
            try:
                cont_mu_plus[k]  = float(cont_up[k].dual_value)
            except Exception:
                pass
            try:
                cont_mu_minus[k] = float(cont_dn[k].dual_value)
            except Exception:
                pass

        self._cont_line     = cont_line
        self._cont_outage   = cont_outage
        self._cont_mu_plus  = cont_mu_plus
        self._cont_mu_minus = cont_mu_minus

        for k, branch in enumerate(branches):
            self.mu_plus[branch.branch_id]  = float(mu_plus[k])
            self.mu_minus[branch.branch_id] = float(mu_minus[k])

        # ------------------------------------------------
        # NODAL LMPs
        # ------------------------------------------------

        for bus in buses:

            i = bus.idx

            base_congestion = float(np.dot(PTDF[:, i], mu_plus - mu_minus))

            cont_congestion = 0.0

            if self.n1_security and LODF is not None:
                for k in range(nc):
                    line   = cont_line[k]
                    outage = cont_outage[k]

                    sensitivity = (
                        PTDF[line, i]
                        + LODF[line, outage] * PTDF[outage, i]
                    )

                    cont_congestion += sensitivity * (
                        cont_mu_plus[k] - cont_mu_minus[k]
                    )

            self.lmps[bus.bus_id] = float(
                -lam + base_congestion + cont_congestion
            )

        # ------------------------------------------------
        # MARGINAL COSTS & REVENUES
        # ------------------------------------------------

        for g, bus in enumerate(generators):
            p  = float(self.pg[g])
            mc = bus.cost_c1 + 2.0 * bus.cost_c2 * p

            self.marginal_costs[bus.bus_id]    = mc
            self.generator_revenue[bus.bus_id] = p * self.lmps[bus.bus_id]

        return self.pg

    # =====================================================
    # UPDATE CASE
    # =====================================================

    def update_case(self):

        if self.pg is None:
            raise ValueError("Run solve() first.")

        for g, bus in enumerate(self.case.generator_buses()):
            bus.pg = float(self.pg[g])

    # =====================================================
    # SUMMARY
    # =====================================================

    def summary(self):

        print()
        print("=" * 70)
        print("RT-SCED RESULTS")
        print("=" * 70)
        print(f"Status          : {self.status}")
        print(f"Objective ($/h) : {self.objective:,.2f}" if self.objective else "Objective: N/A")
        print(f"Total Load (MW) : {self.total_load:,.2f}")
        print(f"Total Gen  (MW) : {self.total_generation:,.2f}")
        print(f"N-1 Security    : {'ON' if self.n1_security else 'OFF'}")

        # ------------------------------------------------
        # DISPATCH
        # ------------------------------------------------

        print()
        print("GENERATOR DISPATCH")
        print("-" * 70)
        print(
            f"{'Bus':>5}"
            f"{'PG (MW)':>12}"
            f"{'MC ($/MWh)':>14}"
            f"{'LMP ($/MWh)':>14}"
            f"{'Revenue ($/h)':>16}"
        )
        print("-" * 70)

        for bus in self.case.generator_buses():
            bid = bus.bus_id
            print(
                f"{bid:5d}"
                f"{self.dispatch.get(bid, 0.0):12.2f}"
                f"{self.marginal_costs.get(bid, 0.0):14.4f}"
                f"{self.lmps.get(bid, 0.0):14.4f}"
                f"{self.generator_revenue.get(bid, 0.0):16.2f}"
            )

        # ------------------------------------------------
        # NODAL LMPs
        # ------------------------------------------------

        print()
        print("NODAL LMPs")
        print("-" * 70)
        print(f"{'Bus':>5}  {'LMP ($/MWh)':>12}  {'VA (deg)':>10}")
        print("-" * 70)

        for bus_id in sorted(self.lmps):
            va_deg = np.rad2deg(self.va.get(bus_id, 0.0))  # radians → degrees here
            print(
                f"{bus_id:5d}"
                f"  {self.lmps[bus_id]:12.4f}"
                f"  {va_deg:10.4f}"
            )

        # ------------------------------------------------
        # BRANCH FLOWS
        # ------------------------------------------------

        print()
        print("BRANCH FLOWS")
        print("-" * 70)
        print(
            f"{'Branch':>7}"
            f"{'From':>6}"
            f"{'To':>6}"
            f"{'Flow (MW)':>12}"
            f"{'Limit (MW)':>12}"
            f"{'Loading %':>11}"
            f"{'mu+':>10}"
            f"{'mu-':>10}"
        )
        print("-" * 70)

        for branch in self.case.branches.values():
            flow  = self.flows.get(branch.branch_id, 0.0)
            limit = branch.flow_max if branch.flow_max > 0 else 1.0
            pct   = abs(flow) / limit * 100.0
            flag  = " !!!" if pct > 99.0 else ""

            print(
                f"{branch.branch_id:7d}"
                f"{branch.from_bus:6d}"
                f"{branch.to_bus:6d}"
                f"{flow:12.2f}"
                f"{limit:12.2f}"
                f"{pct:10.1f}%"
                f"{self.mu_plus.get(branch.branch_id, 0.0):10.4f}"
                f"{self.mu_minus.get(branch.branch_id, 0.0):10.4f}"
                f"{flag}"
            )

        # ------------------------------------------------
        # BINDING CONTINGENCIES
        # ------------------------------------------------

        if len(self._cont_mu_plus) > 0:

            binding = [
                k for k in range(len(self._cont_mu_plus))
                if abs(self._cont_mu_plus[k]) > 1e-6
                or abs(self._cont_mu_minus[k]) > 1e-6
            ]

            if binding:
                print()
                print("BINDING N-1 CONTINGENCIES")
                print("-" * 70)
                print(
                    f"{'Monitor':>9}"
                    f"{'Outage':>9}"
                    f"{'mu+':>14}"
                    f"{'mu-':>14}"
                )
                print("-" * 70)

                for k in binding:
                    print(
                        f"{self._cont_line[k]:9d}"
                        f"{self._cont_outage[k]:9d}"
                        f"{self._cont_mu_plus[k]:14.6f}"
                        f"{self._cont_mu_minus[k]:14.6f}"
                    )

        print("=" * 70)