"""psall/runners/sced_econ.py — SCED with offer/bid curves runner."""

from __future__ import annotations
from typing import Optional
from psall.runners.base import BaseRunner
from psall.logging.logger import PSALLLogger


class SCEDEconRunner(BaseRunner):

    def __init__(
        self,
        case_path: str,
        market_path: str,
        logger: Optional[PSALLLogger] = None,
    ):
        super().__init__(case_path, market_path=market_path, logger=logger)

    def run(self, n1_security: bool = False) -> dict:
        from core_power_system.solvers.sced_econ_solver import SCEDEconSolver
        from core_power_system.solvers.solver_state import SolverState
        from core_power_system.market.analysis.congestion_analyzer import (
            CongestionAnalyzer,
        )

        log = self.log
        generator_offers, demand_bids = self.collect_offers_bids()
        self.print_market_precheck(generator_offers, demand_bids)

        log.section(
            f"SCED-ECON — {'N-1 SECURITY' if n1_security else 'BASE CASE'}",
            module="solver",
        )

        solver = SCEDEconSolver(
            case=self.case,
            generator_offers=generator_offers,
            demand_bids=demand_bids,
            n1_security=n1_security,
        )
        solver.solve()

        lmps     = solver.lmps
        lmp_vals = list(lmps.values())

        # ── LMP summary ───────────────────────────────────────────────
        log.sub("LMP summary", module="solver")
        log.info(f"  Min : ${min(lmp_vals):.4f}  (bus {min(lmps, key=lmps.get)})", module="solver")
        log.info(f"  Max : ${max(lmp_vals):.4f}  (bus {max(lmps, key=lmps.get)})", module="solver")
        log.info(f"  Avg : ${sum(lmp_vals)/len(lmp_vals):.4f}",                    module="solver")
        log.info(f"  Spread : ${max(lmp_vals)-min(lmp_vals):.4f}",                 module="solver")

        # ── nodal LMP table ───────────────────────────────────────────
        log.sub("Nodal LMP table", module="solver")
        log.info(
            f"  {'Bus':>4}  {'Name':<16}  {'LMP ($/MWh)':>12}  "
            f"{'PG (MW)':>9}  {'PD (MW)':>9}",
            module="solver",
        )
        log.rule(module="solver")
        for bus_id in sorted(lmps):
            bus = self.case.buses[bus_id]
            pg  = solver.dispatch.get(bus_id, 0.0)
            pd  = solver.cleared_demand.get(bus_id, bus.pd)
            log.info(
                f"  {bus_id:>4}  {bus.name:<16}  {lmps[bus_id]:>12.4f}  "
                f"{pg:>9.2f}  {pd:>9.2f}",
                module="solver",
            )

        # ── generator settlement ──────────────────────────────────────
        log.sub("Generator settlement", module="market")
        log.info(
            f"  {'GenCo':<14}  {'Bus':>4}  {'PG':>7}  {'LMP':>8}  "
            f"{'Revenue ($/h)':>14}  {'MC':>8}  {'Margin ($/h)':>13}",
            module="market",
        )
        log.rule(module="market")
        total_gen_rev = 0.0
        for genco in self.all_gencos:
            for bus_id in genco.generator_buses:
                pg      = solver.dispatch.get(bus_id, 0.0)
                lmp     = lmps.get(bus_id, 0.0)
                revenue = solver.generator_revenue.get(bus_id, 0.0)
                mc      = solver.marginal_costs.get(bus_id, 0.0)
                cost    = 0.0
                rem     = pg
                for block_mw, block_price in generator_offers.get(bus_id, []):
                    take  = min(block_mw, rem)
                    cost += take * block_price
                    rem  -= take
                    if rem <= 0:
                        break
                total_gen_rev += revenue
                genco.settle_da_energy(bus_id, pg, lmp, hours=1.0)
                genco.add_production_cost(cost)
                log.info(
                    f"  {genco.name:<14}  {bus_id:>4}  {pg:>7.2f}  {lmp:>8.4f}  "
                    f"{revenue:>14.2f}  {mc:>8.4f}  {revenue-cost:>+13.2f}",
                    module="market",
                )

        # ── load settlement ───────────────────────────────────────────
        log.sub("Load settlement", module="market")
        log.info(
            f"  {'LSE':<10}  {'Bus':>4}  {'Cleared':>9}  {'LMP':>8}  "
            f"{'Payment ($/h)':>14}  {'Surplus ($/h)':>14}",
            module="market",
        )
        log.rule(module="market")
        total_load_pay = 0.0
        for lse in self.all_lses:
            for bus_id in lse.load_buses:
                cleared  = solver.cleared_demand.get(bus_id, 0.0)
                lmp      = lmps.get(bus_id, 0.0)
                payment  = cleared * lmp
                bid_blks = lse.bid(bus_id) or []
                rem      = cleared
                bid_val  = 0.0
                for mw, price in sorted(bid_blks, key=lambda b: b[1], reverse=True):
                    take     = min(mw, rem)
                    bid_val += take * price
                    rem     -= take
                    if rem <= 0:
                        break
                total_load_pay += payment
                lse.settle_da_load(bus_id, cleared, lmp, hours=1.0)
                log.info(
                    f"  {lse.name:<10}  {bus_id:>4}  {cleared:>9.2f}  {lmp:>8.4f}  "
                    f"{payment:>14.2f}  {bid_val - payment:>+14.2f}",
                    module="market",
                )

        congestion_rent = max(0.0, total_load_pay - total_gen_rev)
        log.info(f"\n  Total gen revenue   : ${total_gen_rev:,.2f}/h",  module="market")
        log.info(f"  Total load payment  : ${total_load_pay:,.2f}/h",  module="market")
        log.info(f"  Congestion rent     : ${congestion_rent:,.2f}/h", module="market")

        # ── congestion analysis ───────────────────────────────────────
        log.sub("Congestion analysis — top 10", module="solver")
        solver_state = SolverState(case=self.case, solver=solver)
        ca = CongestionAnalyzer(solver_state)
        log.info(
            f"  {'Branch':>7}  {'From→To':^11}  {'Flow':>10}  "
            f"{'Limit':>8}  {'Loading':>8}  {'Status'}",
            module="solver",
        )
        log.rule(module="solver")
        for item in ca.top_constraints(10):
            flag = "◄ BINDING" if item["congested"] else ""
            log.info(
                f"  {item['branch_id']:>7}  {item['from']:>4}→{item['to']:<5}  "
                f"{item['flow']:>10.2f}  {item['limit']:>8.1f}  "
                f"{item['loading']*100:>7.1f}%  {flag}",
                module="solver",
            )

        return {
            "solver"         : "sced_econ",
            "lmps"           : lmps,
            "dispatch"       : solver.dispatch,
            "cleared_demand" : solver.cleared_demand,
            "congestion_rent": congestion_rent,
            "case"           : self.case,
        }
