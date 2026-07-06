"""
congestion_analyzer.py

DCOPF congestion analysis layer.

Uses:
    SolverState (single source of truth)

Computes:
    - line loading
    - congestion ranking
    - critical buses
    - transaction impacts
    - contingency exposure
"""

import numpy as np
from core_power_system.utils.ptdf import PTDFCalculator


class CongestionAnalyzer:

    def __init__(self, state):
        """
        state = SolverState(case, solver)
        """
        self.state = state
        self.case = state.case
        self.solver = state.solver

        # PTDF is structural → built once
        self.ptdf = PTDFCalculator(self.case).build()

    # ======================================================
    # LINE LOADING REPORT
    # ======================================================

    def loading_report(self):

        results = []

        for branch in self.case.branches.values():

            flow = self.state.flows[branch.branch_id]

            loading = abs(flow) / branch.rateA

            results.append({
                "branch_id": branch.branch_id,
                "from": branch.from_bus,
                "to": branch.to_bus,
                "flow": flow,
                "limit": branch.rateA,
                "loading": loading,
                "congested": loading >= 0.99,
            })

        return results

    # ======================================================
    # CONGESTED EDGES
    # ======================================================

    def congested_branches(self, threshold=0.99):

        return [
            r["branch_id"]
            for r in self.loading_report()
            if r["loading"] >= threshold
        ]

    # ======================================================
    # TOP CONSTRAINTS
    # ======================================================

    def top_constraints(self, n=10):

        return sorted(
            self.loading_report(),
            key=lambda x: x["loading"],
            reverse=True
        )[:n]

    # ======================================================
    # PTDF OF A LINE
    # ======================================================

    def line_ptdf(self, branch_id):

        branch_idx = branch_id - 1
        return self.ptdf[branch_idx, :]

    # ======================================================
    # CRITICAL BUSES (FOR A CONSTRAINT)
    # ======================================================

    def critical_buses(self, branch_id, top_n=5):

        branch_idx = branch_id - 1

        row = np.abs(self.ptdf[branch_idx, :])
        ranking = np.argsort(-row)

        buses = list(self.case.buses.values())

        results = []

        for i in ranking[:top_n]:

            results.append({
                "bus": buses[i].bus_id,
                "ptdf": self.ptdf[branch_idx, i],
            })

        return results

    # ======================================================
    # INJECTION IMPACT
    # ======================================================

    def injection_impact(self, bus_id, delta_mw=1.0):

        bus = self.case.buses[bus_id]
        idx = bus.idx

        return self.ptdf[:, idx] * delta_mw

    # ======================================================
    # TRANSACTION IMPACT (source → sink)
    # ======================================================

    def transaction_impact(self, source_bus, sink_bus, mw=1.0):

        s = self.case.buses[source_bus].idx
        t = self.case.buses[sink_bus].idx

        shift = (
            self.ptdf[:, s]
            - self.ptdf[:, t]
        )

        return mw * shift

    # ======================================================
    # OUTAGE IMPACT (LODF-style simulation)
    # ======================================================

    def outage_impact(self, outage_branch_id):

        branches = list(self.case.branches.values())

        outage_idx = outage_branch_id - 1
        preflow = self.state.flows[outage_branch_id]

        post = []

        for branch in branches:

            if branch.branch_id == outage_branch_id:
                post.append(np.nan)
                continue

            new_flow = (
                self.state.flows[branch.branch_id]
            )

            post.append(new_flow)

        return np.array(post)

    # ======================================================
    # RANK CONTINGENCIES
    # ======================================================

    def rank_contingencies(self):

        branches = list(self.case.branches.values())

        results = []

        for outage in branches:

            post = self.outage_impact(outage.branch_id)

            worst_loading = 0.0

            for i, branch in enumerate(branches):

                if branch.branch_id == outage.branch_id:
                    continue

                if np.isnan(post[i]):
                    continue

                loading = abs(post[i]) / branch.rateA
                worst_loading = max(worst_loading, loading)

            results.append({
                "outage": outage.branch_id,
                "worst_loading": worst_loading,
            })

        return sorted(
            results,
            key=lambda x: x["worst_loading"],
            reverse=True
        )

    def binding_constraints(self):

        results = []

        for branch in self.case.branches.values():

            mu_plus = self.state.mu_plus.get(branch.branch_id, 0.0)
            mu_minus = self.state.mu_minus.get(branch.branch_id, 0.0)

            if abs(mu_plus) > 1e-6 or abs(mu_minus) > 1e-6:
                results.append({
                    "branch_id": branch.branch_id,
                    "from": branch.from_bus,
                    "to": branch.to_bus,
                    "mu_plus": mu_plus,
                    "mu_minus": mu_minus,
                    "flow": self.state.flows[branch.branch_id],
                })

        return results

    # ======================================================
    # SUMMARY
    # ======================================================

    def summary(self):

        print("\n" + "=" * 60)
        print("CONGESTION ANALYZER")
        print("=" * 60)

        print("\nTop constrained lines:")

        for item in self.top_constraints(10):

            print(
                f"Line {item['branch_id']:3d} | "
                f"Flow={item['flow']:10.2f} | "
                f"Limit={item['limit']:10.2f} | "
                f"Loading={100*item['loading']:6.2f}%"
            )

        print("=" * 60)