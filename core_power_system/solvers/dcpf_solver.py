"""
dcpf_solver.py

DC Power Flow solver.

Solves B θ = P for bus voltage angles, then computes branch flows.
Angles stored in bus.va as radians (converted to degrees in summary).
"""

import math
import numpy as np


class DCPFSolver:

    def __init__(self, case):

        self.case  = case
        self.theta = None   # radians, shape (nbus,)

    # ======================================================
    # SOLVE
    # ======================================================

    def solve(self):

        B = self.case.build_bbus_dc()
        p = self.case.p_injection_vector()

        slack_idx = self.case.slack_index()

        # Reduce system (remove slack row/col)
        bred = np.delete(np.delete(B, slack_idx, axis=0), slack_idx, axis=1)
        pred = np.delete(p, slack_idx)

        theta_red = np.linalg.solve(bred, pred)

        theta = np.zeros(self.case.bus_count())
        k = 0
        for i in range(self.case.bus_count()):
            if i == slack_idx:
                continue
            theta[i] = theta_red[k]
            k += 1

        self.theta = theta

        self.case.update_bus_voltages(
            vm=np.ones(self.case.bus_count()),
            va=theta,           # radians
        )

        self.write_branch_results()
        return theta

    # ======================================================
    # WRITE BRANCH FLOWS
    # ======================================================

    def write_branch_results(self):

        for branch in self.case.branches.values():
            i = self.case.bus_idx(branch.from_bus)
            j = self.case.bus_idx(branch.to_bus)

            flow = (self.theta[i] - self.theta[j]) / branch.x   # MW

            branch.p_from = float(flow)
            branch.p_to   = float(-flow)
            branch.q_from = 0.0
            branch.q_to   = 0.0
            branch.flow   = float(flow)

    # ======================================================
    # SUMMARY  (matches DC OPF layout)
    # ======================================================

    def summary(self):

        buses    = list(self.case.buses.values())
        branches = list(self.case.branches.values())

        total_gen  = sum(float(getattr(b, "pg", 0.0)) for b in buses)
        total_load = sum(float(b.pd)                   for b in buses)

        print()
        print("=" * 70)
        print("DC POWER FLOW RESULTS")
        print("=" * 70)
        print(f"Total Load (MW) : {total_load:,.2f}")
        print(f"Total Gen  (MW) : {total_gen:,.2f}")

        # ── BUS RESULTS ──────────────────────────────────────────────────
        print()
        print("BUS RESULTS")
        print("-" * 70)
        print(
            f"{'Bus':>5}"
            f"{'Name':>12}"
            f"{'Type':>8}"
            f"{'PG (MW)':>12}"
            f"{'PD (MW)':>12}"
            f"{'VA (deg)':>12}"
        )
        print("-" * 70)

        for bus in sorted(buses, key=lambda b: b.bus_id):
            pg     = float(getattr(bus, "pg", 0.0))
            pd     = float(bus.pd)
            va_deg = float(getattr(bus, "va", 0.0)) #* (180.0 / math.pi)
            print(
                f"{bus.bus_id:5d}"
                f"{getattr(bus, 'name', ''):>12}"
                f"{bus.bus_type:>8}"
                f"{pg:12.2f}"
                f"{pd:12.2f}"
                f"{va_deg:12.4f}"
            )

        # ── BRANCH FLOWS ─────────────────────────────────────────────────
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
        )
        print("-" * 70)

        congested = []
        for br in sorted(branches, key=lambda b: b.branch_id):
            flow  = float(getattr(br, "flow",     0.0))
            limit = float(getattr(br, "flow_max", 9999.0)) or 9999.0
            pct   = abs(flow) / limit * 100.0
            flag  = " !!!" if pct >= 99.0 else ""
            if pct >= 99.0:
                congested.append(br.branch_id)
            print(
                f"{br.branch_id:7d}"
                f"{br.from_bus:6d}"
                f"{br.to_bus:6d}"
                f"{flow:12.2f}"
                f"{limit:12.2f}"
                f"{pct:10.1f}%"
                f"{flag}"
            )

        # ── DIAGNOSTICS ──────────────────────────────────────────────────
        print()
        print("DIAGNOSTICS")
        print(f"  Congested branches : {len(congested)}")
        if congested:
            print(f"  Congested IDs      : {congested}")

        print("=" * 70)