"""
sced_econ_solver.py

Block-offer / block-bid Security Constrained Economic Dispatch.

This is a SEPARATE solver from SCEDSolver, not a modification of it.
SCEDSolver continues to dispatch off bus.cost_c1/cost_c2 (quadratic
cost) and bus.pd (fixed, inelastic load) -- unchanged, still used by
ISOSystem.run_day_ahead/run_real_time.

SCEDEconSolver instead clears:
    - generator offer blocks  { bus_id -> [(mw, price), ...] }
      (from GeneratorCompany.energy_offers)
    - demand bid blocks       { bus_id -> [(mw, price), ...] }
      (from LoadServingEntity.energy_bids)

Bus participation rules
------------------------
  * A bus with a registered offer block is an ECONOMIC GENERATOR.
    Its dispatchable capacity is defined ENTIRELY by its offer
    blocks (NOT by bus.pg_min/bus.pg_max). A generator bus in the
    case with no registered offer is NOT dispatched by this solver
    (contributes zero generation here) -- every generator that
    should run needs an explicit offer curve.

  * A bus with a registered bid block is an ECONOMIC (price-elastic)
    LOAD. Its served demand is defined entirely by its bid blocks
    (NOT by bus.pd). Demand below the bid price clears; demand at or
    above the bid price may be curtailed if the network/other supply
    makes it uneconomic.

  * Any bus with NEITHER an offer nor a bid uses bus.pd as a fixed,
    must-serve load (today's inelastic behavior), unchanged.

Demand blocks clear in price order (highest willingness-to-pay
first) and generator blocks clear in price order (cheapest first).
No explicit sequential-fill constraints are needed for this: a
linear program minimizing (offer_cost - bid_value) over independently
bounded blocks naturally fills the cheapest generation and serves
the highest-value demand first, since that is what minimizes the
objective. (Validated against a small hand-checked example before
writing this solver.)

Reuses the same PTDF/LODF/N-1 contingency machinery and dual
extraction pattern as SCEDSolver, and produces the same core output
attributes (flows, lmps, va, mu_plus, mu_minus) so it slots into
ISOSystem / SolverState / MarketTimeline / CongestionAnalyzer the
same way SCEDSolver does.

Compatible with Python 3.8+.
"""

import cvxpy as cp
import numpy as np

from core_power_system.utils.ptdf import PTDFCalculator
from core_power_system.utils.lodf import LODFCalculator


class SCEDEconSolver:

    def __init__(
        self,
        case,
        generator_offers,
        demand_bids,
        n1_security=True,
    ):
        """
        Parameters
        ----------
        case : PowerSystemCase
        generator_offers : dict
            { bus_id -> [(mw, price), ...] }
        demand_bids : dict
            { bus_id -> [(mw, price), ...] }
        n1_security : bool
            Same meaning as SCEDSolver.n1_security.
        """

        self.case             = case
        self.generator_offers = generator_offers
        self.demand_bids      = demand_bids
        self.n1_security      = n1_security

        # ------------------------------------------------
        # RESULTS  (same names/shapes as SCEDSolver, so
        # SolverState / MarketTimeline / CongestionAnalyzer
        # work unchanged)
        # ------------------------------------------------

        self.status    = None
        self.objective = None

        self.dispatch          = {}   # bus_id (econ gen)  -> cleared MW
        self.pg                = {}   # alias of self.dispatch (SCEDSolver compat)
        self.flows             = {}   # branch_id -> flow (MW)
        self.lmps               = {}   # bus_id    -> LMP ($/MWh)
        self.va                = {}   # bus_id    -> angle (rad)
        self.marginal_costs    = {}   # bus_id (econ gen)  -> price of marginal cleared block
        self.generator_revenue = {}   # bus_id (econ gen)  -> cleared_mw * lmp
        self.mu_plus           = {}   # branch_id -> dual upper
        self.mu_minus          = {}   # branch_id -> dual lower

        # ------------------------------------------------
        # RESULTS  (new, elastic-demand specific)
        # ------------------------------------------------

        self.cleared_demand = {}      # bus_id (econ load) -> cleared MW
        self.demand_value   = {}      # bus_id (econ load) -> cleared_mw * lmp
        self.curtailment    = {}      # bus_id (econ load) -> bid_total_mw - cleared_mw

        self.total_load       = 0.0
        self.total_generation = 0.0

        self._cont_line     = []
        self._cont_outage   = []
        self._cont_mu_plus  = np.array([])
        self._cont_mu_minus = np.array([])

        self._PTDF = None
        self._LODF = None

    # =====================================================
    # BUILD MATRICES  (identical pattern to SCEDSolver)
    # =====================================================

    def build_matrices(self):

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
                self._LODF = None
                self.n1_security = False

        self._validate_matrices()

    def _validate_matrices(self):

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

        buses    = list(self.case.buses.values())
        branches = list(self.case.branches.values())

        nb = len(buses)
        m  = len(branches)

        if self._PTDF is None:
            self.build_matrices()

        PTDF = self._PTDF
        LODF = self._LODF

        # ------------------------------------------------
        # GENERATOR BLOCK VARIABLES
        # ------------------------------------------------
        #
        # gen_block_vars[bus_id] = list of cp.Variable(), one per
        # offer block, each bounded [0, mw]. Sorted ascending by
        # price purely for readability / marginal-block reporting
        # later -- the LP does not require sorted order to clear
        # correctly (validated separately).
        #

        gen_block_vars  = {}
        gen_block_price = {}

        for bus_id, blocks in self.generator_offers.items():

            sorted_blocks = sorted(blocks, key=lambda blk: blk[1])

            gen_block_vars[bus_id]  = [
                cp.Variable(nonneg=True) for _ in sorted_blocks
            ]
            gen_block_price[bus_id] = [
                price for _, price in sorted_blocks
            ]

            block_bounds = [mw for mw, _ in sorted_blocks]

            # store the bound separately, applied as a constraint below
            gen_block_vars[bus_id] = list(
                zip(gen_block_vars[bus_id], block_bounds)
            )

        # ------------------------------------------------
        # DEMAND BLOCK VARIABLES
        # ------------------------------------------------
        #
        # demand_bids stores (proportion, price) pairs where
        # proportion is a fraction of base bus.pd (0..1].
        # Actual MW bound = proportion * snapshot bus.pd,
        # which varies hour-to-hour as CaseProfile scales bus.pd.
        # This is what makes demand clear proportionally to load shape.
        #

        demand_block_vars  = {}
        demand_block_price = {}

        for bus_id, blocks in self.demand_bids.items():

            # snapshot bus.pd for this period (varies with CaseProfile)
            bus_pd = self.case.buses[bus_id].pd

            sorted_blocks = sorted(
                blocks, key=lambda blk: blk[1], reverse=True
            )

            raw_vars = [
                cp.Variable(nonneg=True) for _ in sorted_blocks
            ]
            demand_block_price[bus_id] = [
                price for _, price in sorted_blocks
            ]

            # convert proportion -> actual MW using THIS period's bus.pd
            block_bounds = [
                proportion * bus_pd
                for proportion, _ in sorted_blocks
            ]

            demand_block_vars[bus_id] = list(
                zip(raw_vars, block_bounds)
            )

        # ------------------------------------------------
        # PER-BUS INJECTION EXPRESSIONS
        # ------------------------------------------------
        #
        # inj[i] = (econ generation at bus i, if any)
        #        - (econ cleared demand at bus i, if any)
        #        - (inelastic bus.pd at bus i, if bus i has
        #           NEITHER an offer NOR a bid)
        #
        # Built bus-by-bus rather than via a single matrix multiply,
        # since generator/demand block counts vary per bus.
        #

        inj_terms = [None] * nb   # cvxpy expressions, one per bus row

        for bus in buses:

            i = bus.idx
            terms = []

            if bus.bus_id in gen_block_vars:
                terms.append(
                    cp.sum([v for v, _ in gen_block_vars[bus.bus_id]])
                )

            if bus.bus_id in demand_block_vars:
                terms.append(
                    -cp.sum([v for v, _ in demand_block_vars[bus.bus_id]])
                )

            if (
                bus.bus_id not in gen_block_vars
                and bus.bus_id not in demand_block_vars
            ):
                # inelastic load (or a bus with no load/gen at all,
                # in which case bus.pd is simply 0)
                terms.append(-bus.pd)

            inj_terms[i] = cp.sum(terms) if terms else 0.0

        inj = cp.hstack(inj_terms)             # (nb,) expression
        flows_expr = PTDF @ inj                # (m,)  expression

        # ------------------------------------------------
        # OBJECTIVE
        # ------------------------------------------------
        #
        # minimize:  sum(offer_price * pg_block)
        #          - sum(bid_price   * pd_block)
        #

        gen_cost_terms = []

        for bus_id, blocks in gen_block_vars.items():
            for (v, _mw), price in zip(blocks, gen_block_price[bus_id]):
                gen_cost_terms.append(price * v)

        demand_value_terms = []

        for bus_id, blocks in demand_block_vars.items():
            for (v, _mw), price in zip(blocks, demand_block_price[bus_id]):
                demand_value_terms.append(price * v)

        cost = cp.sum(gen_cost_terms) - cp.sum(demand_value_terms)

        # ------------------------------------------------
        # CONSTRAINTS
        # ------------------------------------------------

        constraints = []

        # block bounds
        block_constraints = []   # kept separately for clarity, not duals

        for bus_id, blocks in gen_block_vars.items():
            for v, mw in blocks:
                c = (v <= mw)
                constraints.append(c)
                block_constraints.append(c)

        for bus_id, blocks in demand_block_vars.items():
            for v, mw in blocks:
                c = (v <= mw)
                constraints.append(c)
                block_constraints.append(c)

        # power balance:
        #   sum(all gen blocks) == sum(all demand blocks)
        #                          + sum(inelastic bus.pd)
        #
        # Equivalent to: sum(inj) == 0 (net injection across the
        # whole system must balance), since inj already nets
        # generation against both elastic and inelastic load per
        # bus. Expressed this way (sum(inj) == 0) rather than
        # rebuilding separate gen/load totals, since inj is already
        # assembled and this is exactly the system balance.

        balance = (cp.sum(inj) == 0)
        constraints.append(balance)

        total_inelastic_load = sum(
            bus.pd
            for bus in buses
            if bus.bus_id not in gen_block_vars
            and bus.bus_id not in demand_block_vars
        )

        # Base-case flow limits
        flow_upper = []
        flow_lower = []

        for k, branch in enumerate(branches):
            c_up = flows_expr[k] <= branch.flow_max
            c_dn = flows_expr[k] >= branch.flow_min
            constraints += [c_up, c_dn]
            flow_upper.append(c_up)
            flow_lower.append(c_dn)

        # N-1 contingency constraints (identical pattern to SCEDSolver)
        cont_up     = []
        cont_dn     = []
        cont_line   = []
        cont_outage = []

        if self.n1_security and LODF is not None:

            print(
                f"Adding N-1 constraints "
                f"({m}×{m-1} = {m*(m-1)} pairs)...",
                end=" ",
            )

            for outage in range(m):
                fk = flows_expr[outage]

                for line in range(m):
                    if line == outage:
                        continue

                    lodf_val = float(LODF[line, outage])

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

        if prob.status not in ("optimal", "optimal_inaccurate") and verbose_on_fail:
            print(f"\nSolver returned '{prob.status}'. Retrying with verbose=True...\n")
            prob.solve(solver=solver, verbose=True)

        self.status    = prob.status
        self.objective = float(prob.value) if prob.value is not None else None

        if prob.status not in ("optimal", "optimal_inaccurate"):
            raise RuntimeError(
                f"SCEDEcon infeasible/failed (status={self.status}). "
                f"Check that total offered generation MW can cover "
                f"cleared demand + inelastic load "
                f"({total_inelastic_load:.1f} MW), and that flow "
                f"limits are not too tight."
            )

        # ------------------------------------------------
        # DISPATCH RESULTS  (generator side)
        # ------------------------------------------------

        for bus_id, blocks in gen_block_vars.items():
            total = sum(float(v.value) for v, _mw in blocks)
            self.dispatch[bus_id] = total
            # write back onto the case so downstream flow/state
            # reads (e.g. SolverState.pg, which reads bus.pg) see
            # the cleared dispatch, same convention as SCEDSolver
            self.case.buses[bus_id].pg = total

        self.pg = self.dispatch   # alias, SCEDSolver-compatible name

        # any econ-generator-eligible bus not in generator_offers
        # was never a variable in this solve at all; leave its
        # bus.pg untouched is WRONG by the same bug class found
        # earlier in SCEDSolver -- so explicitly zero any bus that
        # is a case generator_buses() member but has no offer here,
        # to avoid a stale bus.pg leaking into the flow recomputation.
        offered_ids = set(gen_block_vars.keys())

        for bus in self.case.generator_buses():
            if bus.bus_id not in offered_ids:
                bus.pg = 0.0

        # ------------------------------------------------
        # DISPATCH RESULTS  (demand side)
        # ------------------------------------------------

        for bus_id, blocks in demand_block_vars.items():

            total = sum(float(v.value) for v, _mw in blocks)
            bid_total = sum(mw for _v, mw in blocks)

            self.cleared_demand[bus_id] = total
            self.curtailment[bus_id]    = bid_total - total

        self.total_generation = sum(self.dispatch.values())

        self.total_load = (
            sum(self.cleared_demand.values())
            + total_inelastic_load
        )

        # ------------------------------------------------
        # FLOW RESULTS
        # ------------------------------------------------
        #
        # Recompute injections from CLEARED values only (never
        # from stale bus.pg/bus.pd of buses that weren't part of
        # this solve), to avoid the phantom-injection bug found
        # earlier in SCEDSolver. Every bus's contribution here is
        # either freshly written cleared dispatch/demand, or the
        # genuinely-fixed bus.pd of a non-participating bus.
        #

        injections = np.zeros(nb)

        for bus in buses:
            i = bus.idx

            gen_i  = self.dispatch.get(bus.bus_id, 0.0)
            load_i = (
                self.cleared_demand[bus.bus_id]
                if bus.bus_id in self.cleared_demand
                else bus.pd if (
                    bus.bus_id not in gen_block_vars
                    and bus.bus_id not in demand_block_vars
                )
                else 0.0
            )

            injections[i] = gen_i - load_i

        flow_values = PTDF @ injections

        for k, branch in enumerate(branches):
            branch.p_flow = float(flow_values[k])
            branch.flow   = float(flow_values[k])
            self.flows[branch.branch_id] = branch.p_flow

        # ------------------------------------------------
        # ANGLE RECOVERY  (identical pattern to SCEDSolver)
        # ------------------------------------------------

        try:
            B         = self.case.build_bbus_dc()
            slack_idx = self.case.slack_index()
            keep      = [i for i in range(nb) if i != slack_idx]

            theta_red = np.linalg.solve(
                B[np.ix_(keep, keep)],
                injections[keep] / self.case.base_mva,
            )

            theta       = np.zeros(nb)
            theta[keep] = theta_red

            self.case.update_bus_voltages(
                vm=np.ones(nb),
                va=theta,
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
                mu_plus[k] = float(flow_upper[k].dual_value)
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
                cont_mu_plus[k] = float(cont_up[k].dual_value)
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
        # NODAL LMPs  (identical decomposition to SCEDSolver)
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
        # MARGINAL COSTS, REVENUE, DEMAND VALUE
        # ------------------------------------------------
        #
        # marginal_costs[bus_id]: price of the highest-price block
        # that cleared with nonzero MW for that generator (i.e. the
        # generator's own marginal block price) -- NOT the system
        # lambda. Useful for comparing a generator's own bid
        # structure against the system clearing price (lmps).
        #

        for bus_id, blocks in gen_block_vars.items():

            cleared_prices = [
                price
                for (v, _mw), price in zip(blocks, gen_block_price[bus_id])
                if float(v.value) > 1e-6
            ]

            self.marginal_costs[bus_id] = (
                max(cleared_prices) if cleared_prices else 0.0
            )

            self.generator_revenue[bus_id] = (
                self.dispatch[bus_id] * self.lmps[bus_id]
            )

        for bus_id in demand_block_vars:

            self.demand_value[bus_id] = (
                self.cleared_demand[bus_id] * self.lmps[bus_id]
            )

        return self.dispatch

    # =====================================================
    # SUMMARY
    # =====================================================

    def summary(self):

        print()
        print("=" * 70)
        print("SCED-ECON RESULTS  (block offers / block bids)")
        print("=" * 70)
        print(f"Status          : {self.status}")
        print(f"Objective ($/h) : {self.objective:,.2f}" if self.objective else "Objective: N/A")
        print(f"Total Load (MW) : {self.total_load:,.2f}")
        print(f"Total Gen  (MW) : {self.total_generation:,.2f}")
        print(f"N-1 Security    : {'ON' if self.n1_security else 'OFF'}")

        print()
        print("GENERATOR DISPATCH (offer-block clearing)")
        print("-" * 70)
        print(
            f"{'Bus':>5}{'PG (MW)':>12}{'Marg.Blk($)':>14}"
            f"{'LMP ($/MWh)':>14}{'Revenue ($/h)':>16}"
        )
        print("-" * 70)

        for bus_id in sorted(self.dispatch):
            print(
                f"{bus_id:5d}"
                f"{self.dispatch[bus_id]:12.2f}"
                f"{self.marginal_costs.get(bus_id, 0.0):14.4f}"
                f"{self.lmps.get(bus_id, 0.0):14.4f}"
                f"{self.generator_revenue.get(bus_id, 0.0):16.2f}"
            )

        print()
        print("DEMAND CLEARING (bid-block clearing)")
        print("-" * 70)
        print(
            f"{'Bus':>5}{'Cleared(MW)':>14}{'Curtailed(MW)':>16}"
            f"{'LMP ($/MWh)':>14}{'Value ($/h)':>14}"
        )
        print("-" * 70)

        for bus_id in sorted(self.cleared_demand):
            print(
                f"{bus_id:5d}"
                f"{self.cleared_demand[bus_id]:14.2f}"
                f"{self.curtailment.get(bus_id, 0.0):16.2f}"
                f"{self.lmps.get(bus_id, 0.0):14.4f}"
                f"{self.demand_value.get(bus_id, 0.0):14.2f}"
            )

        print("=" * 70)