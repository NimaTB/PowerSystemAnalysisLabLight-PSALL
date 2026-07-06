"""
dcopf_solver.py

DC Optimal Power Flow.

Decision variables : pg (generator output), theta (bus voltage angles)
Objective          : minimize quadratic generation cost
Constraints        : power balance, generator limits, branch flow limits

Angle units
-----------
Power balance is written with MW injections and per-unit reactances:

    pg[g] - pd[k]  =  Σ (1/x_ij) * (θᵢ - θⱼ)    [MW = (1/pu) * θ]

So the cvxpy θ variables have units MW·pu.  After solving, divide by
base_mva to obtain radians and store in bus.va (matching SCED convention).
Branch flows (θᵢ-θⱼ)/x are already in MW because MW·pu / pu = MW.
"""

import math

import cvxpy as cp
import numpy as np


class DCOPFSolver:

    def __init__(self, case):

        self.case = case

        self.theta           = None   # np.array (nbus,) radians
        self.pg              = None   # np.array (ng,)   MW

        self.flows           = {}     # branch_id → MW
        self.lmps            = {}     # bus_id    → $/MWh
        self.mu_plus         = {}     # branch_id → dual upper
        self.mu_minus        = {}     # branch_id → dual lower

        self.objective_value = None
        self.status          = None

    # ======================================================
    # SOLVE
    # ======================================================

    def solve(self):

        case     = self.case
        buses    = list(case.buses.values())
        branches = list(case.branches.values())
        base_mva = case.base_mva

        nbus = len(buses)
        bus_to_idx = {bus.bus_id: k for k, bus in enumerate(buses)}

        # ── generator buses ──────────────────────────────────────────────
        gen_buses = [b for b in buses if b.bus_type.upper() in ("SLACK", "PV")]
        gen_idx   = [bus_to_idx[b.bus_id] for b in gen_buses]
        ng        = len(gen_buses)

        # ── decision variables ───────────────────────────────────────────
        theta = cp.Variable(nbus)
        pg    = cp.Variable(ng)

        # ── objective ────────────────────────────────────────────────────
        cost = sum(
            getattr(bus, "cost_c2", 0.01) * cp.square(pg[g])
            + getattr(bus, "cost_c1", 20.0) * pg[g]
            + getattr(bus, "cost_c0", 0.0)
            for g, bus in enumerate(gen_buses)
        )

        # ── constraints ──────────────────────────────────────────────────
        constraints = []

        # slack angle reference
        constraints.append(theta[bus_to_idx[case.slack_bus().bus_id]] == 0)

        # KCL at each bus  (MW injections, pu reactances → θ in MW·pu)
        pbc = []
        for k, bus in enumerate(buses):
            injection = -bus.pd
            if k in gen_idx:
                injection = injection + pg[gen_idx.index(k)]

            flow_sum = sum(
                (1.0 / br.x) * (
                    theta[bus_to_idx[br.from_bus]] - theta[bus_to_idx[br.to_bus]]
                ) * (1 if bus_to_idx[br.from_bus] == k else -1)
                for br in branches
                if bus_to_idx[br.from_bus] == k or bus_to_idx[br.to_bus] == k
            )

            c = (injection - flow_sum == 0)
            constraints.append(c)
            pbc.append(c)

        # generator limits
        for g, bus in enumerate(gen_buses):
            constraints += [pg[g] >= bus.pg_min, pg[g] <= bus.pg_max]

        # branch flow limits (capture duals)
        flow_upper = []
        flow_lower = []
        for br in branches:
            i   = bus_to_idx[br.from_bus]
            j   = bus_to_idx[br.to_bus]
            fij = (theta[i] - theta[j]) / br.x   # MW (see docstring)
            c_up = (fij <=  br.rateA)
            c_dn = (fij >= -br.rateA)
            constraints += [c_up, c_dn]
            flow_upper.append(c_up)
            flow_lower.append(c_dn)

        # ── solve ─────────────────────────────────────────────────────────
        prob = cp.Problem(cp.Minimize(cost), constraints)
        prob.solve()

        self.status          = prob.status
        self.objective_value = prob.value

        if prob.status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE):
            raise RuntimeError(f"DCOPF failed: {prob.status}")

        # ── angles: divide by base_mva → radians ─────────────────────────
        theta_pu = theta.value / base_mva          # radians
        self.theta = theta_pu

        # ── dispatch ──────────────────────────────────────────────────────
        self.pg = pg.value
        for g, bus in enumerate(gen_buses):
            bus.pg = float(self.pg[g])

        # ── bus voltages / angles ─────────────────────────────────────────
        for k, bus in enumerate(buses):
            bus.va = float(theta_pu[k])            # radians
            bus.vm = 1.0

        # ── branch flows (already in MW) ──────────────────────────────────
        for k, br in enumerate(branches):
            i   = bus_to_idx[br.from_bus]
            j   = bus_to_idx[br.to_bus]
            fij = float((theta.value[i] - theta.value[j]) / br.x)
            br.flow   = fij
            br.p_from = fij
            br.p_to   = -fij
            self.flows[br.branch_id] = fij

        # ── nodal LMPs ────────────────────────────────────────────────────
        for k, bus in enumerate(buses):
            lmp = -float(pbc[k].dual_value)
            self.lmps[bus.bus_id] = lmp
            bus.lmp = lmp

        # ── branch duals ──────────────────────────────────────────────────
        for k, br in enumerate(branches):
            try:
                self.mu_plus[br.branch_id]  = float(flow_upper[k].dual_value)
            except Exception:
                self.mu_plus[br.branch_id]  = 0.0
            try:
                self.mu_minus[br.branch_id] = float(flow_lower[k].dual_value)
            except Exception:
                self.mu_minus[br.branch_id] = 0.0

        return self

    # ======================================================
    # UPDATE CASE
    # ======================================================

    def update_case(self):
        if self.pg is None:
            raise ValueError("Run solve() first.")
        for g, bus in enumerate(
            b for b in self.case.buses.values()
            if b.bus_type.upper() in ("SLACK", "PV")
        ):
            bus.pg = float(self.pg[g])

    # ======================================================
    # SUMMARY  (matches RT-SCED layout)
    # ======================================================

    def summary(self):

        buses    = list(self.case.buses.values())
        branches = list(self.case.branches.values())
        gen_buses = [b for b in buses if b.bus_type.upper() in ("SLACK", "PV")]

        total_gen  = sum(getattr(b, "pg", 0.0) for b in buses)
        total_load = sum(b.pd for b in buses)

        print()
        print("=" * 70)
        print("DC OPF RESULTS")
        print("=" * 70)
        print(f"Status          : {self.status}")
        if self.objective_value is not None:
            print(f"Objective ($/h) : {self.objective_value:,.2f}")
        print(f"Total Load (MW) : {total_load:,.2f}")
        print(f"Total Gen  (MW) : {total_gen:,.2f}")

        # ── GENERATOR DISPATCH ───────────────────────────────────────────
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

        for bus in gen_buses:
            pg      = float(getattr(bus, "pg",  0.0))
            mc      = bus.cost_c1 + 2.0 * bus.cost_c2 * pg
            lmp     = self.lmps.get(bus.bus_id, 0.0)
            revenue = pg * lmp
            print(
                f"{bus.bus_id:5d}"
                f"{pg:12.2f}"
                f"{mc:14.4f}"
                f"{lmp:14.4f}"
                f"{revenue:16.2f}"
            )

        # ── NODAL LMPs ───────────────────────────────────────────────────
        print()
        print("NODAL LMPs")
        print("-" * 70)
        print(
            f"{'Bus':>5}"
            f"{'LMP ($/MWh)':>14}"
            f"{'VA (deg)':>12}"
        )
        print("-" * 70)

        for bus_id in sorted(self.lmps):
            bus    = self.case.buses[bus_id]
            va_deg = float(getattr(bus, "va", 0.0)) * (180.0 / math.pi)
            print(
                f"{bus_id:5d}"
                f"  {self.lmps[bus_id]:12.4f}"
                f"  {va_deg:10.4f}"
            )

        lmp_vals = list(self.lmps.values())
        print(
            f"\n  LMP range : "
            f"${min(lmp_vals):.4f} \u2013 ${max(lmp_vals):.4f} / MWh"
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
            f"{'mu+':>10}"
            f"{'mu-':>10}"
        )
        print("-" * 70)

        congested = []
        for br in branches:
            flow  = self.flows.get(br.branch_id, 0.0)
            limit = float(getattr(br, "rateA", 9999.0)) or 9999.0
            pct   = abs(flow) / limit * 100.0
            flag  = " !!!" if pct >= 99.0 else ""
            if pct >= 99.0:
                congested.append(br.branch_id)
            mup = self.mu_plus.get(br.branch_id,  0.0)
            mum = self.mu_minus.get(br.branch_id, 0.0)
            print(
                f"{br.branch_id:7d}"
                f"{br.from_bus:6d}"
                f"{br.to_bus:6d}"
                f"{flow:12.2f}"
                f"{limit:12.2f}"
                f"{pct:10.1f}%"
                f"{mup:10.4f}"
                f"{mum:10.4f}"
                f"{flag}"
            )

        # ── DIAGNOSTICS ──────────────────────────────────────────────────
        print()
        print("DIAGNOSTICS")
        print(f"  Congested branches : {len(congested)}")
        if congested:
            print(f"  Congested IDs      : {congested}")
        if lmp_vals:
            print(f"  LMP spread ($/MWh) : {max(lmp_vals) - min(lmp_vals):.4f}")

        print("=" * 70)