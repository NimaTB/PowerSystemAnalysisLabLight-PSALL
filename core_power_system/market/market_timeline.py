# market_timeline.py

import numpy as np


class DayAheadMarketState:
    """Stores all Day-Ahead (DA) results for a single operating day."""

    def __init__(self, hours=24):
        self.hours = hours

        self.commitment    = {}
        self.dispatch      = {}
        self.lmps          = {}
        self.congestion    = {}

        # { hour -> { bus_id -> cleared_mw } }
        # Populated only for elastic (bid-covered) buses.
        # Inelastic buses are absent from this dict --
        # use bus.pd for those.
        self.cleared_demand = {}

    def add_hour(self, hour, state):
        """
        state : SolverState for that DA hour.
        """

        self.lmps[hour]       = dict(state.lmps)
        self.congestion[hour] = dict(state.flows)

        # --------------------------------------------------
        # DISPATCH
        # --------------------------------------------------

        dispatch = {}

        if isinstance(state.pg, dict):
            dispatch = dict(state.pg)

        elif isinstance(state.pg, np.ndarray):
            for i, value in enumerate(state.pg, start=1):
                dispatch[i] = float(value)

        else:
            raise TypeError(f"Unsupported state.pg type: {type(state.pg)}")

        self.dispatch[hour] = dispatch

        # --------------------------------------------------
        # CLEARED DEMAND  (elastic buses only)
        # --------------------------------------------------

        self.cleared_demand[hour] = dict(state.cleared_demand)

    # --------------------------------------------------
    # GETTERS
    # --------------------------------------------------

    def get_commitment(self, gen_id, hour):
        return self.commitment.get(gen_id, {}).get(hour, 0.0)

    def get_dispatch(self, gen_id, hour):
        return self.dispatch.get(hour, {}).get(gen_id, 0.0)

    def get_lmp(self, bus_id, hour):
        return self.lmps.get(hour, {}).get(bus_id, 0.0)

    def get_cleared_demand(self, bus_id, hour):
        return self.cleared_demand.get(hour, {}).get(bus_id, None)

    def average_lmp(self, bus_id):

        values = [
            self.lmps[h][bus_id]
            for h in self.lmps
            if bus_id in self.lmps[h]
        ]

        if not values:
            return 0.0

        return float(np.mean(values))


class MarketTimeline:
    """Central ISO market timeline with SCUC, DA, RT, FTR, and settlements."""

    def __init__(self, hours=24, rt_intervals_per_hour=4):
        self.hours = hours
        self.rt_intervals_per_hour = rt_intervals_per_hour
        self.rt_intervals = hours * rt_intervals_per_hour

        # =================================================
        # CASE INFO
        # =================================================
        self.case = None
        self.generator_ids = []
        self.bus_ids = []

        # =================================================
        # SCUC RESULTS
        # =================================================
        self.scuc_state    = None
        self.scuc_commitment = {}
        self.scuc_dispatch   = {}
        self.scuc_startups   = {}
        self.scuc_cost       = 0.0

        # =================================================
        # DAY-AHEAD MARKET
        # =================================================
        self.day_ahead_market = DayAheadMarketState(hours=hours)

        # backward-compat aliases
        self.da_commitment  = self.day_ahead_market.commitment
        self.da_dispatch    = self.day_ahead_market.dispatch
        self.da_lmps        = self.day_ahead_market.lmps
        self.da_congestion  = self.day_ahead_market.congestion

        # =================================================
        # REAL-TIME MARKET
        # =================================================
        self.rt_states      = {}
        self.rt_dispatch    = {}
        self.rt_lmps        = {}
        self.rt_congestion  = {}
        self.rt_cleared_demand = {}   # { interval -> { bus_id -> cleared_mw } }

        # =================================================
        # FTR RESULTS
        # =================================================
        self.ftr_results  = {}
        self.ftr_revenue  = 0.0

        # =================================================
        # SETTLEMENT RESULTS
        # =================================================
        self.settlement_results = {}
        self.participant_pnl    = {}
        self.generator_revenue  = {}
        self.load_cost          = {}
        self.congestion_rent    = {}
        self.auction_revenue    = 0.0

    # =====================================================
    # REGISTER CASE
    # =====================================================

    def register_case(self, case):
        self.case          = case
        self.generator_ids = [b.bus_id for b in case.generator_buses()]
        self.bus_ids       = [b.bus_id for b in case.buses.values()]

    # =====================================================
    # LOAD SCUC RESULTS
    # =====================================================

    def load_scuc(self, scuc):
        self.scuc_state      = scuc
        self.scuc_commitment = dict(scuc.commitment)
        self.scuc_dispatch   = dict(scuc.pg)
        self.scuc_startups   = getattr(scuc, "startup", {})
        self.scuc_cost       = getattr(scuc, "total_cost", 0.0)

        self.day_ahead_market.commitment = dict(self.scuc_commitment)
        self.day_ahead_market.dispatch   = dict(self.scuc_dispatch)

        self.da_commitment = self.day_ahead_market.commitment
        self.da_dispatch   = self.day_ahead_market.dispatch

    # =====================================================
    # DAY-AHEAD MARKET
    # =====================================================

    def add_da_hour(self, hour, state):
        """state : SolverState for that DA hour."""
        self.day_ahead_market.add_hour(hour, state)

    def load_day_ahead_results(self, da_results):
        """
        Bulk-load a {hour -> SolverState} dict, as returned by
        ISOSystem.run_day_ahead(profile).
        """
        for hour, state in da_results.items():
            self.add_da_hour(hour, state)

    # =====================================================
    # DA HELPERS
    # =====================================================

    def get_da_dispatch(self, hour, gen_id):
        return self.day_ahead_market.dispatch.get(hour, {}).get(gen_id, 0.0)

    def get_da_lmp(self, hour, bus_id):
        return self.day_ahead_market.lmps.get(hour, {}).get(bus_id, 0.0)

    def get_da_flow(self, hour, line_id):
        return self.day_ahead_market.congestion.get(hour, {}).get(line_id, 0.0)

    def get_da_cleared_demand(self, hour, bus_id):
        """
        Return cleared demand (MW) at an elastic load bus for a
        given DA hour, or None if that bus was inelastic that hour.
        """
        return self.day_ahead_market.cleared_demand.get(hour, {}).get(bus_id, None)

    # =====================================================
    # REAL-TIME MARKET
    # =====================================================

    def add_rt_interval(self, interval, state):
        """state : SolverState for that RT interval."""

        self.rt_states[interval]         = state
        self.rt_lmps[interval]           = dict(state.lmps)
        self.rt_congestion[interval]     = dict(state.flows)
        self.rt_cleared_demand[interval] = dict(state.cleared_demand)

        dispatch = {}

        if isinstance(state.pg, dict):
            dispatch = dict(state.pg)

        elif isinstance(state.pg, np.ndarray):
            for i, value in enumerate(state.pg, start=1):
                dispatch[i] = float(value)

        else:
            raise TypeError(f"Unsupported state.pg type: {type(state.pg)}")

        self.rt_dispatch[interval] = dispatch

    def load_real_time_results(self, rt_results):
        """
        Bulk-load a {interval -> SolverState} dict, as returned by
        ISOSystem.run_real_time(profile).
        """
        for interval, state in rt_results.items():
            self.add_rt_interval(interval, state)

    # =====================================================
    # RT HELPERS
    # =====================================================

    def get_rt_dispatch(self, interval, gen_id):
        return self.rt_dispatch.get(interval, {}).get(gen_id, 0.0)

    def get_rt_lmp(self, interval, bus_id):
        return self.rt_lmps.get(interval, {}).get(bus_id, 0.0)

    def get_rt_flow(self, interval, line_id):
        return self.rt_congestion.get(interval, {}).get(line_id, 0.0)

    def get_rt_cleared_demand(self, interval, bus_id):
        """
        Return cleared demand (MW) at an elastic load bus for a
        given RT interval, or None if that bus was inelastic.
        """
        return self.rt_cleared_demand.get(interval, {}).get(bus_id, None)

    # =====================================================
    # AVERAGE LMPs  (used by settlement for virtual traders)
    # =====================================================

    def average_da_lmp(self, bus_id):
        return self.day_ahead_market.average_lmp(bus_id)

    def average_rt_lmp(self, bus_id):
        """
        Average LMP across all RT intervals for a given bus.
        Returns 0.0 if no RT results are loaded yet.
        """
        values = [
            self.rt_lmps[t][bus_id]
            for t in self.rt_lmps
            if bus_id in self.rt_lmps[t]
        ]

        if not values:
            return 0.0

        return float(np.mean(values))

    # =====================================================
    # FTR RESULTS
    # =====================================================

    def load_ftr_results(self, results):
        self.ftr_results = results

    # =====================================================
    # SETTLEMENT RESULTS
    # =====================================================

    def load_settlement(self, settlement):
        self.settlement_results = settlement
        self.participant_pnl   = getattr(settlement, "participant_pnl",   {})
        self.generator_revenue = getattr(settlement, "generator_revenue",  {})
        self.load_cost         = getattr(settlement, "load_cost",          {})
        self.congestion_rent   = getattr(settlement, "congestion_rent",    {})
        self.auction_revenue   = getattr(settlement, "auction_revenue",    0.0)

    # =====================================================
    # SUMMARY
    # =====================================================

    def summary(self):

        print("\n" + "=" * 70)
        print("MARKET TIMELINE")
        print("=" * 70)
        print(f"DA Hours       : {self.hours}")
        print(f"RT Intervals   : {self.rt_intervals}")
        print(f"Generators     : {len(self.generator_ids)}")
        print(f"Buses          : {len(self.bus_ids)}")
        print(f"SCUC loaded    : {self.scuc_state is not None}")
        print(f"DA states      : {len(self.day_ahead_market.lmps)}")
        print(f"RT states      : {len(self.rt_states)}")
        print(f"FTR loaded     : {bool(self.ftr_results)}")
        print(f"Settlement loaded: {bool(self.settlement_results)}")
        print("=" * 70)

    # =====================================================
    # EXPORT
    # =====================================================

    def to_dict(self):
        return {
            "scuc_commitment":     self.scuc_commitment,
            "scuc_dispatch":       self.scuc_dispatch,
            "scuc_startups":       self.scuc_startups,
            "scuc_cost":           self.scuc_cost,
            "da_commitment":       self.day_ahead_market.commitment,
            "da_dispatch":         self.day_ahead_market.dispatch,
            "da_lmps":             self.day_ahead_market.lmps,
            "da_congestion":       self.day_ahead_market.congestion,
            "da_cleared_demand":   self.day_ahead_market.cleared_demand,
            "rt_dispatch":         self.rt_dispatch,
            "rt_lmps":             self.rt_lmps,
            "rt_congestion":       self.rt_congestion,
            "rt_cleared_demand":   self.rt_cleared_demand,
            "ftr_results":         self.ftr_results,
            "participant_pnl":     self.participant_pnl,
            "generator_revenue":   self.generator_revenue,
            "load_cost":           self.load_cost,
            "congestion_rent":     self.congestion_rent,
            "auction_revenue":     self.auction_revenue,
        }