"""psall/runners/dcpf.py — DC Power Flow runner."""

from __future__ import annotations
from typing import Optional
from psall.runners.base import BaseRunner
from psall.logging.logger import PSALLLogger


class DCPFRunner(BaseRunner):

    def __init__(self, case_path: str, logger: Optional[PSALLLogger] = None):
        super().__init__(case_path, logger=logger)

    def run(self, show_plot: bool = False) -> dict:
        from core_power_system.solvers.dcpf_solver import DCPFSolver

        log = self.log
        log.section("DC POWER FLOW", module="solver")

        solver = DCPFSolver(self.case)
        solver.solve()

        # ── bus table ─────────────────────────────────────────────────
        log.sub("Bus voltage angles", module="solver")
        log.info(
            f"  {'Bus':>5}  {'Name':<16}  {'Type':>6}  "
            f"{'PG (MW)':>9}  {'PD (MW)':>9}  {'VA (deg)':>10}",
            module="solver",
        )
        log.rule(module="solver")

        import math
        for bus in sorted(self.case.buses.values(), key=lambda b: b.bus_id):
            pg     = float(getattr(bus, "pg", 0.0))
            pd     = float(bus.pd)
            va_deg = float(getattr(bus, "va", 0.0)) * (180.0 / math.pi)
            log.info(
                f"  {bus.bus_id:>5}  {getattr(bus,'name',''):>16}  "
                f"{bus.bus_type:>6}  {pg:>9.2f}  {pd:>9.2f}  {va_deg:>10.4f}",
                module="solver",
            )

        # ── branch table ──────────────────────────────────────────────
        log.sub("Branch flows", module="solver")
        log.info(
            f"  {'Branch':>7}  {'From':>5}  {'To':>5}  "
            f"{'Flow (MW)':>10}  {'Limit (MW)':>10}  {'Loading %':>10}",
            module="solver",
        )
        log.rule(module="solver")

        congested = []
        for br in sorted(self.case.branches.values(), key=lambda b: b.branch_id):
            flow  = float(getattr(br, "flow", 0.0))
            limit = float(getattr(br, "flow_max", 9999.0)) or 9999.0
            pct   = abs(flow) / limit * 100.0
            flag  = " !!!" if pct >= 99.0 else ""
            if pct >= 99.0:
                congested.append(br.branch_id)
            log.info(
                f"  {br.branch_id:>7}  {br.from_bus:>5}  {br.to_bus:>5}  "
                f"{flow:>10.2f}  {limit:>10.2f}  {pct:>9.1f}%{flag}",
                module="solver",
            )

        # ── diagnostics ───────────────────────────────────────────────
        log.sub("Diagnostics", module="solver")
        total_gen  = sum(float(getattr(b,"pg",0.0)) for b in self.case.buses.values())
        total_load = sum(float(b.pd)                for b in self.case.buses.values())
        log.info(f"  Total Load (MW)     : {total_load:,.2f}", module="solver")
        log.info(f"  Total Gen  (MW)     : {total_gen:,.2f}",  module="solver")
        log.info(f"  Congested branches  : {len(congested)}",  module="solver")
        if congested:
            log.info(f"  Congested IDs       : {congested}", module="solver")

        if show_plot:
            from core_plot.graph_plot import GraphPlot
            log.info("  Opening interactive network plot…", module="plot")
            GraphPlot(self.case).show_interactive()

        return {"solver": "dcpf", "case": self.case}