# market_simulation.py

from core_power_system.solvers.sced_econ_solver import SCEDEconSolver
from core_power_system.market.iso_system import ISOSystem
from core_power_system.utils.case_profile import CaseProfile
from core_power_system.market.market_model import MarketModel
from core_power_system.market.settlement import SettlementEngine
from core_power_system.market.market_timeline import MarketTimeline
from core_power_system.market.analysis.congestion_analyzer import CongestionAnalyzer
from core_power_system.market.analysis.ftr_analyzer import FTRAnalyzer
from core_power_system.market.participants.generator_company import GeneratorCompany
from core_power_system.market.participants.load_serving_entity import LoadServingEntity
from core_power_system.market.participants.congestion_trader import CongestionTrader
from core_power_system.market.participants.ftr_trader import FTRTrader
from core_power_system.market.participants.virtual_trader import VirtualTrader
from core_power_system.market.participants.participant_offers import (
    collect_generator_offers,
    collect_demand_bids,
)


class MarketSimulation:

    def __init__(
        self,
        case,
        hours=24,
        rt_intervals_per_hour=2,
        da_load_shape=None,
        rt_load_shape=None,
    ):

        self.case = case

        self.iso = ISOSystem(case, SCEDEconSolver)

        self.profile = CaseProfile(
            case,
            hours=hours,
            rt_intervals_per_hour=rt_intervals_per_hour,
            da_load_shape=da_load_shape,
            rt_load_shape=rt_load_shape,
        )

        self.timeline = MarketTimeline(
            hours=hours,
            rt_intervals_per_hour=rt_intervals_per_hour,
        )

        self.timeline.register_case(case)

        self.settlement_engine = None

        # ---------------------------------
        # Participants
        # ---------------------------------

        self.participants          = {}
        self.generator_companies   = {}
        self.load_serving_entities = {}
        self.ftr_traders           = {}
        self.virtual_traders       = {}

        # ---------------------------------
        # Cached offers/bids
        # Rebuilt whenever add_participant() is called,
        # so they are always in sync with registered participants.
        # ---------------------------------

        self._generator_offers = {}   # { bus_id -> [(mw, price), ...] }
        self._demand_bids      = {}   # { bus_id -> [(mw, price), ...] }

        # ---------------------------------
        # Results
        # ---------------------------------

        self.scuc_state        = None
        self.day_ahead_states  = {}
        self.real_time_states  = {}

    # =====================================================
    # OFFER / BID COLLECTION
    # =====================================================

    def _rebuild_offers_and_bids(self):
        """
        Rebuild _generator_offers and _demand_bids from all currently
        registered participants. Called automatically after every
        add_participant() call so the dicts are always current.
        """
        self._generator_offers = collect_generator_offers(
            self.generator_companies.values()
        )
        self._demand_bids = collect_demand_bids(
            self.load_serving_entities.values()
        )

    @property
    def generator_offers(self):
        """Live view of current generator offers."""
        return self._generator_offers

    @property
    def demand_bids(self):
        """Live view of current demand bids."""
        return self._demand_bids

    # =====================================================
    # PARTICIPANTS
    # =====================================================

    def add_participant(self, participant):

        self.participants[participant.participant_id] = participant

        if isinstance(participant, GeneratorCompany):
            self.generator_companies[participant.participant_id] = participant

        elif isinstance(participant, LoadServingEntity):
            self.load_serving_entities[participant.participant_id] = participant

        elif isinstance(participant, FTRTrader):
            self.ftr_traders[participant.participant_id] = participant

        elif isinstance(participant, VirtualTrader):
            # VirtualTrader now covers all financial-only traders,
            # including what was previously CongestionTrader
            self.virtual_traders[participant.participant_id] = participant

        self._rebuild_offers_and_bids()
    # =====================================================
    # SCUC
    # =====================================================

    def run_scuc(self):

        print()
        print("=" * 80)
        print("RUNNING SCUC")
        print("=" * 80)

        self.scuc_state = self.iso.solve_scuc(self.profile)
        self.timeline.scuc_state = self.scuc_state

        return self.scuc_state

    # =====================================================
    # DAY-AHEAD MARKET
    # =====================================================

    def run_day_ahead(self):

        print()
        print("=" * 80)
        print("RUNNING DAY-AHEAD MARKET")
        print("=" * 80)

        self._check_offers_and_bids()

        self.day_ahead_states = self.iso.run_day_ahead(
            profile          = self.profile,
            generator_offers = self._generator_offers,
            demand_bids      = self._demand_bids,
        )

        self.timeline.load_day_ahead_results(self.day_ahead_states)

        return self.day_ahead_states

    # =====================================================
    # REAL-TIME MARKET
    # =====================================================

    def run_real_time(self):

        print()
        print("=" * 80)
        print("RUNNING REAL-TIME MARKET")
        print("=" * 80)

        self._check_offers_and_bids()

        self.real_time_states = self.iso.run_real_time(
            profile          = self.profile,
            generator_offers = self._generator_offers,
            demand_bids      = self._demand_bids,
        )

        self.timeline.load_real_time_results(self.real_time_states)

        return self.real_time_states

    # =====================================================
    # SETTLEMENT
    # =====================================================

    def run_settlement(self):
        self.settlement_engine = SettlementEngine(self.timeline)
        self.settlement_engine.run()

        # write settlement back to participant objects
        self.settlement_engine._write_back_to_participants(
            self.generator_companies,
            self.load_serving_entities,
        )

        if self.virtual_traders:
            self.settlement_engine.settle_virtual_traders(self.virtual_traders)

        self.timeline.load_settlement(self.settlement_engine)
        return self.settlement_engine

    # =====================================================
    # ANALYTICS
    # Require offers/bids because they re-run the solver.
    # Use the last DA hour's state when available (hour 0
    # otherwise) so the analysis reflects actual market conditions.
    # =====================================================

    def _latest_state(self):
        """
        Return the most recent SolverState available, preferring
        the last DA hour. Falls back to a fresh single solve if
        no DA results exist yet.
        """
        if self.day_ahead_states:
            last_hour = max(self.day_ahead_states.keys())
            return self.day_ahead_states[last_hour]

        # no DA run yet — solve once on the base case
        self._check_offers_and_bids()
        return self.iso.solve(
            generator_offers=self._generator_offers,
            demand_bids=self._demand_bids,
        )

    def market_model(self, state=None):
        """
        Return a MarketModel built from `state`.
        Defaults to the latest available SolverState.
        """
        state = state or self._latest_state()
        return MarketModel(state)

    def congestion_analyzer(self, state=None):
        """
        Return a CongestionAnalyzer built from `state`.
        Defaults to the latest available SolverState.
        """
        state = state or self._latest_state()
        return CongestionAnalyzer(state)

    def ftr_analyzer(self, state=None):
        """
        Return an FTRAnalyzer built from `state`.
        Defaults to the latest available SolverState.
        """
        state  = state or self._latest_state()
        market = MarketModel(state)
        return FTRAnalyzer(state, market)

    def virtual_analyzer(self, state=None):
        """
        Return a summary of virtual trader positions and PnL
        using actual DA/RT prices from the timeline.
        """
        results = {}

        for pid, trader in self.virtual_traders.items():
            results[pid] = {
                "name":    trader.name,
                "pnl":     getattr(trader, "virtual_pnl", 0.0),
                "cash":    trader.cash,
                "positions": list(getattr(trader, "virtual_positions", [])),
            }

        return results

    """
    PATCH for market_simulation_v0.py
    ==================================
    Two methods need to be added/changed to make demand bid blocks scale
    with CaseProfile's hourly bus.pd variation:

    1. Add _finalize_bids() -- converts all LSE bid blocks from absolute
       MW to proportions of base bus.pd using the CASE's current bus.pd
       values. Called once before the first solve.

    2. Update _check_offers_and_bids() -- calls _finalize_bids() on
       first run, so the runner script needs no changes.

    Everything else in MarketSimulation is unchanged.
    """

    # -----------------------------------------------------------------------
    # ADD THIS METHOD to MarketSimulation (paste anywhere in the class body)
    # -----------------------------------------------------------------------

    def _finalize_bids(self):
        """
        Convert all LSE bid blocks from absolute MW to proportions of
        each bus's base pd (case.buses[bus_id].pd at call time).

        Called once automatically before the first solve. Safe to call
        multiple times -- LoadServingEntity.to_proportional() is
        idempotent after the first conversion.

        This enables SCEDEconSolver to scale bid block bounds per period
        as: actual_mw = proportion * snapshot_bus.pd, so cleared demand
        naturally tracks the CaseProfile's hourly load shape instead of
        staying fixed at the original absolute MW values.
        """

        for lse in self.load_serving_entities.values():
            for bus_id in lse.energy_bids:
                base_pd = self.case.buses[bus_id].pd
                lse.to_proportional(bus_id, base_pd)

        # rebuild the demand_bids dict so the proportions are picked up
        self._rebuild_offers_and_bids()

    def _check_offers_and_bids(self):
        """
        Finalize bid proportions (idempotent) then validate that
        SCEDEconSolver has what it needs.
        """

        # convert bids to proportions on first call
        self._finalize_bids()

        if not self._generator_offers:
            raise RuntimeError(
                "No generator offers registered. "
                "Add GeneratorCompany participants with set_offer_curve() "
                "before running DA or RT markets."
            )

        if not self._demand_bids:
            raise RuntimeError(
                "No demand bids registered. "
                "Add LoadServingEntity participants with set_bid() "
                "before running DA or RT markets."
            )

    # =====================================================
    # FULL SIMULATION
    # =====================================================

    def run(self):

        self.run_scuc()
        self.run_day_ahead()
        self.run_real_time()
        self.run_settlement()

    # =====================================================
    # SUMMARY  (unchanged from original)
    # =====================================================

    def summary(self):

        print()
        print("=" * 100)
        print("MARKET SIMULATION SUMMARY")
        print("=" * 100)

        print(f"Case Name              : {self.case.name}")
        print(f"Base MVA               : {self.case.base_mva}")
        print(f"DA Hours               : {self.timeline.hours}")
        print(f"RT Intervals           : {self.timeline.rt_intervals}")
        print(f"Generator offers buses : {sorted(self._generator_offers.keys())}")
        print(f"Demand bid buses       : {sorted(self._demand_bids.keys())}")
        print()

        print("-" * 100)
        print("PARTICIPANTS")
        print("-" * 100)
        print(f"Total Participants     : {len(self.participants)}")
        print(f"Generator Companies    : {len(self.generator_companies)}")
        print(f"LSEs                   : {len(self.load_serving_entities)}")
        print(f"FTR Traders            : {len(self.ftr_traders)}")
        print(f"Virtual Traders        : {len(self.virtual_traders)}")

        for p in self.participants.values():
            print(
                f"  {p.participant_id} | "
                f"{p.__class__.__name__:20s} | "
                f"{p.name}"
            )

        print()
        print("-" * 100)
        print("SCUC")
        print("-" * 100)

        if self.scuc_state is not None and hasattr(self.scuc_state, "commitment"):
            for gen, status in self.scuc_state.commitment.items():
                print(f"Generator {gen:3d} Commitment = {status}")

        print()
        print("-" * 100)
        print("DAY-AHEAD MARKET")
        print("-" * 100)

        total_da_generation = 0.0

        for hour, state in self.day_ahead_states.items():
            print()
            print(f"Hour {hour}")

            if hasattr(state, "pg"):
                hour_gen = sum(state.pg.values()) if isinstance(state.pg, dict) else 0.0
                total_da_generation += hour_gen
                print(f"  Total Generation : {hour_gen:.2f} MW")

            if hasattr(state, "lmps") and state.lmps:
                lmps = list(state.lmps.values())
                print(f"  LMP Range        : {min(lmps):.2f} -> {max(lmps):.2f}")

            if hasattr(state, "cleared_demand") and state.cleared_demand:
                total_cleared = sum(state.cleared_demand.values())
                print(f"  Cleared demand   : {total_cleared:.2f} MW  "
                      f"({len(state.cleared_demand)} elastic buses)")

        print()
        print(f"Total DA Energy Cleared : {total_da_generation:.2f} MW")

        print()
        print("-" * 100)
        print("REAL-TIME MARKET")
        print("-" * 100)

        total_rt_generation = 0.0

        for interval, state in self.real_time_states.items():
            if hasattr(state, "pg"):
                total_rt_generation += (
                    sum(state.pg.values())
                    if isinstance(state.pg, dict) else 0.0
                )

        print(f"Total RT Generation : {total_rt_generation:.2f} MW")
        print(f"RT Intervals Solved : {len(self.real_time_states)}")

        print()
        print("-" * 100)
        print("SETTLEMENT")
        print("-" * 100)

        if self.settlement_engine is not None:
            se = self.settlement_engine

            total_gen_revenue = sum(se.total_revenue.values())
            total_load_cost   = sum(se.load_cost.values())

            print(f"Generator Revenue : {total_gen_revenue:15.2f}")
            print(f"Load Payments     : {total_load_cost:15.2f}")
            print(f"Congestion Rent   : {se.total_congestion_rent:15.2f}")
            print(f"FTR Payouts       : {se.total_ftr_payouts:15.2f}")
            print(f"Revenue Adequate  : {se.revenue_adequacy_check()}")

        print()
        print("-" * 100)
        print("GENERATOR COMPANIES")
        print("-" * 100)

        for genco in self.generator_companies.values():
            print(
                f"{genco.name:25s}"
                f" Revenue={genco.energy_revenue:12.2f}"
                f" Cost={genco.production_cost:12.2f}"
                f" Margin={genco.gross_margin():12.2f}"
            )

        print()
        print("-" * 100)
        print("LOAD SERVING ENTITIES")
        print("-" * 100)

        for lse in self.load_serving_entities.values():
            print(
                f"{lse.name:25s}"
                f" Energy={lse.energy_mwh:12.2f} MWh"
                f" Cost={lse.energy_cost:12.2f}"
                f" AvgPrice={lse.average_price():10.2f}"
            )

        print()
        print("-" * 100)
        print("FTR TRADERS")
        print("-" * 100)

        for trader in self.ftr_traders.values():
            print(f"{trader.name:25s} FTRPnL={trader.ftr_pnl:12.2f}")

        print()
        print("-" * 100)
        print("VIRTUAL / CONGESTION TRADERS")
        print("-" * 100)

        for trader in self.virtual_traders.values():
            pnl = getattr(trader, "virtual_pnl",
                  getattr(trader, "congestion_pnl", 0.0))
            print(f"{trader.name:25s} PnL={pnl:12.2f}")

        print()
        print("-" * 100)
        print("MARKET BALANCE")
        print("-" * 100)

        if self.settlement_engine is not None:
            se        = self.settlement_engine
            total_gen = sum(se.total_revenue.values())
            total_load = sum(se.load_cost.values())
            surplus   = total_load - total_gen - se.total_ftr_payouts

            print(f"Load Payments     : {total_load:15.2f}")
            print(f"Generator Revenue : {total_gen:15.2f}")
            print(f"FTR Payouts       : {se.total_ftr_payouts:15.2f}")
            print(f"Residual Surplus  : {surplus:15.2f}")

        print()
        print("=" * 100)