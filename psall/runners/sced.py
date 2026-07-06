"""psall/runners/sced.py — SCED (quadratic cost) runner."""

from __future__ import annotations
from typing import Optional
from psall.runners.base import BaseRunner
from psall.logging.logger import PSALLLogger


class SCEDRunner(BaseRunner):

    def __init__(self, case_path: str, logger: Optional[PSALLLogger] = None):
        super().__init__(case_path, logger=logger)

    def run(self, show_plot: bool = False) -> dict:
        from core_power_system.solvers.sced_solver import SCEDSolver

        log = self.log
        log.section("RT-SCED", module="solver")

        solver = SCEDSolver(self.case)
        solver.solve()
        solver.update_case()

        buses    = list(self.case.buses.values())
        branches = list(self.case.branches.values())
        gen_buses = self.case.generator_buses()
        total_gen  = sum(float(getattr(b,"pg",0.0)) for b in buses)
        total_load = sum(float(b.pd)                for b in buses)
        lmps       = solver.lmps

        log.info(f"\n  Status          : {solver.status}",          module="solver")
        log.info(f"  Objective ($/h) : {solver.objective:,.2f}",    module="solver")
        log.info(f"  Total Load (MW) : {total_load:,.2f}",          module="solver")
        log.info(f"  Total Gen  (MW) : {total_gen:,.2f}",           module="solver")
        log.info(f"  N-1 Security    : {'ON' if solver.n1_security else 'OFF'}", module="solver")

        # ── dispatch ──────────────────────────────────────────────────
        log.sub("Generator dispatch", module="solver")
        log.info(
            f"  {'Bus':>5}  {'PG (MW)':>10}  {'MC ($/MWh)':>12}  "
            f"{'LMP ($/MWh)':>12}  {'Revenue ($/h)':>14}",
            module="solver",
        )
        log.rule(module="solver")
        for bus in gen_buses:
            pg      = solver.dispatch.get(bus.bus_id, 0.0)
            mc      = solver.marginal_costs.get(bus.bus_id, 0.0)
            lmp     = lmps.get(bus.bus_id, 0.0)
            revenue = solver.generator_revenue.get(bus.bus_id, 0.0)
            log.info(
                f"  {bus.bus_id:>5}  {pg:>10.2f}  {mc:>12.4f}  "
                f"{lmp:>12.4f}  {revenue:>14.2f}",
                module="solver",
            )

        # ── nodal LMPs ────────────────────────────────────────────────
        log.sub("Nodal LMPs", module="solver")
        log.info(
            f"  {'Bus':>5}  {'LMP ($/MWh)':>12}  {'VA (deg)':>10}",
            module="solver",
        )
        log.rule(module="solver")
        import numpy as np
        for bus_id in sorted(lmps):
            bus    = self.case.buses[bus_id]
            va_deg = float(np.rad2deg(getattr(bus,"va",0.0)))
            log.info(
                f"  {bus_id:>5}  {lmps[bus_id]:>12.4f}  {va_deg:>10.4f}",
                module="solver",
            )
        lmp_vals = list(lmps.values())
        log.info(
            f"\n  LMP range : ${min(lmp_vals):.4f} – ${max(lmp_vals):.4f} / MWh",
            module="solver",
        )

        # ── branch flows ──────────────────────────────────────────────
        log.sub("Branch flows", module="solver")
        log.info(
            f"  {'Branch':>7}  {'From':>5}  {'To':>5}  "
            f"{'Flow (MW)':>10}  {'Limit (MW)':>10}  {'Loading %':>10}  "
            f"{'mu+':>8}  {'mu-':>8}",
            module="solver",
        )
        log.rule(module="solver")
        congested = []
        for br in sorted(branches, key=lambda b: b.branch_id):
            flow  = solver.flows.get(br.branch_id, 0.0)
            limit = float(getattr(br,"flow_max",9999.0)) or 9999.0
            pct   = abs(flow) / limit * 100.0
            mup   = solver.mu_plus.get(br.branch_id,  0.0)
            mum   = solver.mu_minus.get(br.branch_id, 0.0)
            flag  = " !!!" if pct >= 99.0 else ""
            if pct >= 99.0:
                congested.append(br.branch_id)
            log.info(
                f"  {br.branch_id:>7}  {br.from_bus:>5}  {br.to_bus:>5}  "
                f"{flow:>10.2f}  {limit:>10.2f}  {pct:>9.1f}%  "
                f"{mup:>8.4f}  {mum:>8.4f}{flag}",
                module="solver",
            )

        log.sub("Diagnostics", module="solver")
        log.info(f"  Congested branches  : {len(congested)}",       module="solver")
        if congested:
            log.info(f"  Congested IDs       : {congested}",        module="solver")
        log.info(
            f"  LMP spread ($/MWh)  : {max(lmp_vals) - min(lmp_vals):.4f}",
            module="solver",
        )

        if show_plot:
            from core_plot.graph_plot import GraphPlot
            log.info("  Opening interactive network plot…", module="plot")
            GraphPlot(self.case).show_interactive()

        return {"solver": "sced", "case": self.case, "lmps": lmps,
                "dispatch": solver.dispatch}