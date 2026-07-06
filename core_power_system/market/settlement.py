# settlement.py

import numpy as np


class SettlementEngine:
    """
    Converts market outcomes (LMPs, dispatch, cleared demand) into
    financial settlements for every participant.

    Reads exclusively from MarketTimeline -- never re-solves anything.
    """

    def __init__(self, timeline):

        self.timeline = timeline

        # generator revenue
        self.da_revenue    = {}
        self.rt_revenue    = {}
        self.total_revenue = {}

        # load cost  (per bus_id, not per LSE)
        self.load_cost = {}

        # congestion
        self.congestion_rent      = {}
        self.total_congestion_rent = 0.0

        # FTR
        self.ftr_payouts      = {}
        self.total_ftr_payouts = 0.0
        self.auction_revenue   = 0.0

        # PnL  { "GEN_{id}" / "LOAD_{id}" / "VIRT_{id}" -> float }
        self.participant_pnl = {}

    # =====================================================
    # RUN
    # =====================================================

    def run(self):

        print("\n" + "=" * 80)
        print("RUNNING SETTLEMENT")
        print("=" * 80)

        self.energy_settlement()
        self.load_settlement()
        self.congestion_settlement()
        self.ftr_settlement()
        self.virtual_settlement()
        self.compute_pnl()
        # self.timeline.load_settlement(self)

    # =====================================================
    # GENERATOR ENERGY SETTLEMENT
    # =====================================================

    # settlement.py — fix energy_settlement() RT deviation logic

    def energy_settlement(self):
        """
        DA settlement: full cleared MW × DA LMP per hour.
        RT settlement: DEVIATION only (rt_mw - da_mw) × RT LMP per interval.
                       Scaled by 1/rt_intervals_per_hour to convert to $/h.
        """

        for gen_id in self.timeline.generator_ids:

            # ------------------------------------------------
            # DA REVENUE  (unchanged — full dispatch × DA LMP)
            # ------------------------------------------------

            da_rev = 0.0
            for hour in self.timeline.day_ahead_market.lmps:
                mw = self.timeline.get_da_dispatch(hour, gen_id)
                lmp = self.timeline.get_da_lmp(hour, gen_id)
                da_rev += mw * lmp

            self.da_revenue[gen_id] = da_rev

            # ------------------------------------------------
            # RT REVENUE  (deviation from DA only)
            # ------------------------------------------------
            #
            # Real ISO settlement rule:
            #   RT payment = (RT_mw - DA_mw) × RT_LMP × interval_hours
            #
            # Positive deviation (RT > DA): generator earns more at RT price.
            # Negative deviation (RT < DA): generator pays back at RT price.
            # Net total = DA settlement + RT deviation settlement.
            #
            # This avoids double-counting: the generator already received
            # DA_mw × DA_LMP for every hour in the DA settlement above.

            rt_rev = 0.0
            rtiph = self.timeline.rt_intervals_per_hour
            interval_hours = 1.0 / rtiph  # e.g. 0.5h for 2 intervals/hour

            for interval in self.timeline.rt_states:
                rt_hour = interval // rtiph

                rt_mw = self.timeline.get_rt_dispatch(interval, gen_id)
                rt_lmp = self.timeline.get_rt_lmp(interval, gen_id)

                da_mw = self.timeline.get_da_dispatch(rt_hour, gen_id)

                deviation = rt_mw - da_mw

                rt_rev += deviation * rt_lmp * interval_hours

            self.rt_revenue[gen_id] = rt_rev
            self.total_revenue[gen_id] = da_rev + rt_rev

    # def _write_back_to_participants(self, gencos, lses):
    #     """
    #     Push settlement results back onto participant objects so
    #     GenCo.energy_revenue and LSE.energy_cost reflect actual settlement.
    #     """
    #     # Generators
    #     for genco in gencos.values():
    #         for bus_id in genco.generator_buses:
    #             rev = self.total_revenue.get(bus_id, 0.0)
    #             genco.energy_revenue += rev
    #             genco.da_revenue += self.da_revenue.get(bus_id, 0.0)
    #             genco.rt_revenue += self.rt_revenue.get(bus_id, 0.0)
    #             genco.energy_mwh += sum(
    #                 self.timeline.get_da_dispatch(h, bus_id)
    #                 for h in self.timeline.day_ahead_market.lmps
    #             )
    #
    #     # LSEs
    #     for lse in lses.values():
    #         for bus_id in lse.load_buses:
    #             cost = self.load_cost.get(bus_id, 0.0)
    #             lse.energy_cost += cost
    #             lse.da_cost += cost  # simplified: all cost attributed to DA
    #             lse.energy_mwh += sum(
    #                 (self.timeline.get_da_cleared_demand(h, bus_id) or 0.0)
    #                 for h in self.timeline.day_ahead_market.lmps
    #             )

    def _write_back_to_participants(self, generator_companies, load_serving_entities):
        """
        Push settled revenues/costs back onto participant objects
        so GeneratorCompany.energy_revenue and LoadServingEntity.energy_cost
        reflect actual settlement rather than staying at 0.
        """

        for genco in generator_companies.values():
            for bus_id in genco.generator_buses:
                da_rev = self.da_revenue.get(bus_id, 0.0)
                rt_rev = self.rt_revenue.get(bus_id, 0.0)
                lmp_da = (
                    self.timeline.average_da_lmp(bus_id)
                    if da_rev > 0 else 0.0
                )
                lmp_rt = (
                    self.timeline.average_rt_lmp(bus_id)
                    if rt_rev > 0 else 0.0
                )
                mw_da = self.da_revenue.get(bus_id, 0.0) / lmp_da if lmp_da else 0.0
                mw_rt = self.rt_revenue.get(bus_id, 0.0) / lmp_rt if lmp_rt else 0.0

                if da_rev != 0.0:
                    genco.settle_da_energy(bus_id, mw_da, lmp_da, hours=1.0)
                if rt_rev != 0.0:
                    genco.settle_rt_energy(
                        bus_id, mw_rt, lmp_rt,
                        hours=1.0 / self.timeline.rt_intervals_per_hour,
                    )

        for lse in load_serving_entities.values():
            for bus_id in lse.load_buses:
                cost = self.load_cost.get(bus_id, 0.0)
                lmp = self.timeline.average_da_lmp(bus_id)
                if cost > 0.0 and lmp > 0.0:
                    mwh = cost / lmp
                    lse.settle_da_load(bus_id, mwh / self.timeline.hours, lmp,
                                       hours=self.timeline.hours)

    # =====================================================
    # LOAD SETTLEMENT
    # =====================================================

    # settlement.py — fix load_settlement() to also include RT deviation

    def load_settlement(self):
        """
        DA cost : cleared_mw × DA_LMP per hour  (elastic: cleared, inelastic: bus.pd)
        RT cost : deviation × RT_LMP per interval  (same sign convention as generators)
        """

        rtiph = self.timeline.rt_intervals_per_hour
        interval_hours = 1.0 / rtiph

        for bus in self.timeline.case.buses.values():

            cost = 0.0

            # DA cost
            for hour, lmp_dict in self.timeline.day_ahead_market.lmps.items():
                lmp = lmp_dict.get(bus.bus_id, 0.0)
                cleared = self.timeline.get_da_cleared_demand(hour, bus.bus_id)
                mw = cleared if cleared is not None else bus.pd
                cost += mw * lmp

            # RT deviation cost
            for interval in self.timeline.rt_states:
                rt_hour = interval // rtiph
                rt_lmp = self.timeline.get_rt_lmp(interval, bus.bus_id)

                rt_cleared = self.timeline.get_rt_cleared_demand(interval, bus.bus_id)
                da_cleared = self.timeline.get_da_cleared_demand(rt_hour, bus.bus_id)

                if rt_cleared is not None:
                    # elastic bus
                    da_mw = da_cleared if da_cleared is not None else 0.0
                    deviation = rt_cleared - da_mw
                else:
                    # inelastic bus
                    rt_pd = self.timeline.rt_states[interval].pd.get(bus.bus_id, bus.pd)
                    da_pd = bus.pd  # base case pd (approximate)
                    deviation = rt_pd - da_pd

                cost += deviation * rt_lmp * interval_hours

            if cost > 0.0:
                self.load_cost[bus.bus_id] = cost

    # =====================================================
    # CONGESTION SETTLEMENT
    # =====================================================

    def congestion_settlement(self):
        """
        Real congestion rent:
            CR = sum_buses(load_payment) - sum_generators(energy_revenue)

        This is the standard identity: in a competitive market without
        losses, congestion rent exactly equals the surplus of load
        payments over generator revenues. It accrues to the ISO/TSO
        and is used to fund FTR payouts.
        """

        total_load_payment = sum(self.load_cost.values())
        total_gen_revenue  = sum(self.total_revenue.values())

        self.total_congestion_rent = max(
            0.0,
            total_load_payment - total_gen_revenue,
        )

    # =====================================================
    # FTR SETTLEMENT
    # =====================================================

    def ftr_settlement(self):
        # Placeholder -- FTR payouts based on nodal price differences
        # will be implemented when FTRAuction is built out.
        self.total_ftr_payouts = 0.0

    # =====================================================
    # VIRTUAL TRADER SETTLEMENT
    # =====================================================

    def virtual_settlement(self):
        """
        For every VirtualTrader registered on the timeline's case,
        populate each position with the actual average DA and RT LMP
        at its bus, then call settle_virtuals() to compute PnL.

        DA price  = average LMP across all DA hours at that bus.
        RT price  = average LMP across all RT intervals at that bus.

        This replaces the old approach of manually passing da_price /
        rt_price to add_inc() / add_dec() -- prices now come from
        actual market results.
        """

        # virtual traders are stored on the MarketSimulation, not on
        # the timeline directly. We access them via timeline.settlement_results
        # or, more directly, require the caller to pass virtual_traders.
        # Since SettlementEngine only holds a reference to timeline, we
        # expose a method that MarketSimulation calls explicitly, or store
        # virtual_traders on the timeline at registration time.
        #
        # For now: this is a no-op stub that gets filled by
        # settle_virtual_traders(virtual_traders) called from MarketSimulation.
        pass

    # settlement.py — settle_virtual_traders fix

    def settle_virtual_traders(self, virtual_traders):
        """
        Populate actual DA/RT prices into each VirtualTrader's
        positions, then compute and settle their PnL.
        """
        for trader in virtual_traders.values():

            # skip participants that aren't virtual traders
            # (e.g. CongestionTrader was here before — now removed)
            if not hasattr(trader, "settle_virtuals"):
                continue

            buses_in_portfolio = {pos["bus"] for pos in trader.virtual_positions}

            for bus_id in buses_in_portfolio:
                da_lmp = self.timeline.average_da_lmp(bus_id)
                rt_lmp = self.timeline.average_rt_lmp(bus_id)
                trader.populate_prices(bus=bus_id, da_price=da_lmp, rt_price=rt_lmp)

            pnl = trader.settle_virtuals()

            self.participant_pnl[f"VIRT_{trader.participant_id}"] = pnl
    # =====================================================
    # PnL SUMMARY
    # =====================================================

    def compute_pnl(self):
        """
        Build participant_pnl from generator revenues and load costs.
        Virtual trader PnL is populated by settle_virtual_traders().
        """

        for gen_id, revenue in self.total_revenue.items():
            self.participant_pnl[f"GEN_{gen_id}"] = revenue

        for bus_id, cost in self.load_cost.items():
            self.participant_pnl[f"LOAD_{bus_id}"] = -cost

    # =====================================================
    # REVENUE ADEQUACY
    # =====================================================

    def revenue_adequacy_check(self):
        """
        The ISO is revenue-adequate if congestion rent >= FTR payouts.
        """
        return self.total_congestion_rent >= self.total_ftr_payouts

    # =====================================================
    # SUMMARY
    # =====================================================

    def summary(self):

        print("\n" + "=" * 80)
        print("SETTLEMENT")
        print("=" * 80)

        print("Generator Revenue (DA / RT / TOTAL):")
        print("-" * 80)

        for gen_id in self.timeline.generator_ids:
            da    = self.da_revenue.get(gen_id, 0.0)
            rt    = self.rt_revenue.get(gen_id, 0.0)
            total = self.total_revenue.get(gen_id, 0.0)
            print(
                f"  Gen {gen_id:2d} | "
                f"DA={da:12.2f} | "
                f"RT={rt:12.2f} | "
                f"TOTAL={total:12.2f}"
            )

        print("\nLoad Costs:")
        print("-" * 80)

        for bus_id, cost in self.load_cost.items():
            print(f"  Load Bus {bus_id:2d} | Cost={cost:12.2f}")

        print(f"\nCongestion Rent  : {self.total_congestion_rent:12.2f}")
        print(f"FTR Payouts      : {self.total_ftr_payouts:12.2f}")
        print(f"Revenue Adequate : {self.revenue_adequacy_check()}")

        print("\nParticipant PnL:")
        print("-" * 80)

        for name, pnl in self.participant_pnl.items():
            print(f"  {name:20s} | PnL={pnl:12.2f}")

        print("=" * 80)

# class SettlementEngine:
#     """
#     Converts market outcomes (LMPs, dispatch, cleared demand) into
#     financial settlements for every participant.
#
#     Reads exclusively from MarketTimeline -- never re-solves anything.
#     """
#
#     def __init__(self, timeline):
#
#         self.timeline = timeline
#
#         # generator revenue
#         self.da_revenue    = {}
#         self.rt_revenue    = {}
#         self.total_revenue = {}
#
#         # load cost  (per bus_id, not per LSE)
#         self.load_cost = {}
#
#         # congestion
#         self.congestion_rent      = {}
#         self.total_congestion_rent = 0.0
#
#         # FTR
#         self.ftr_payouts      = {}
#         self.total_ftr_payouts = 0.0
#         self.auction_revenue   = 0.0
#
#         # PnL  { "GEN_{id}" / "LOAD_{id}" / "VIRT_{id}" -> float }
#         self.participant_pnl = {}
#
#     # =====================================================
#     # RUN
#     # =====================================================
#
#     def run(self):
#
#         print("\n" + "=" * 80)
#         print("RUNNING SETTLEMENT")
#         print("=" * 80)
#
#         self.energy_settlement()
#         self.load_settlement()
#         self.congestion_settlement()
#         self.ftr_settlement()
#         self.virtual_settlement()
#         self.compute_pnl()
#         self.timeline.load_settlement(self)
#
#     # =====================================================
#     # GENERATOR ENERGY SETTLEMENT
#     # =====================================================
#
#     def energy_settlement(self):
#         """
#         Revenue = sum over hours of  dispatch[gen_id][hour] * LMP[gen_bus][hour]
#         Then add RT revenue (scaled by 1/rt_intervals_per_hour for $/MWh → $/interval).
#         """
#
#         for gen_id in self.timeline.generator_ids:
#
#             # DA revenue
#             da_rev = 0.0
#             for hour in self.timeline.day_ahead_market.lmps:
#                 mw  = self.timeline.get_da_dispatch(hour, gen_id)
#                 lmp = self.timeline.get_da_lmp(hour, gen_id)
#                 da_rev += mw * lmp
#             self.da_revenue[gen_id] = da_rev
#
#             # RT revenue
#             rt_rev = 0.0
#             scale  = 1.0 / self.timeline.rt_intervals_per_hour
#
#             for interval, state in self.timeline.rt_states.items():
#                 # only settle generators that were actually part of this solve
#                 if gen_id not in state.generator_offers:
#                     continue
#                 mw  = self.timeline.get_rt_dispatch(interval, gen_id)
#                 lmp = self.timeline.get_rt_lmp(interval, gen_id)
#                 rt_rev += mw * lmp * scale
#             self.rt_revenue[gen_id] = rt_rev
#
#             self.total_revenue[gen_id] = da_rev + rt_rev
#
#     def _write_back_to_participants(self, gencos, lses):
#         """
#         Push settlement results back onto participant objects so
#         GenCo.energy_revenue and LSE.energy_cost reflect actual settlement.
#         """
#         # Generators
#         for genco in gencos.values():
#             for bus_id in genco.generator_buses:
#                 rev = self.total_revenue.get(bus_id, 0.0)
#                 genco.energy_revenue += rev
#                 genco.da_revenue += self.da_revenue.get(bus_id, 0.0)
#                 genco.rt_revenue += self.rt_revenue.get(bus_id, 0.0)
#                 genco.energy_mwh += sum(
#                     self.timeline.get_da_dispatch(h, bus_id)
#                     for h in self.timeline.day_ahead_market.lmps
#                 )
#
#         # LSEs
#         for lse in lses.values():
#             for bus_id in lse.load_buses:
#                 cost = self.load_cost.get(bus_id, 0.0)
#                 lse.energy_cost += cost
#                 lse.da_cost += cost  # simplified: all cost attributed to DA
#                 lse.energy_mwh += sum(
#                     (self.timeline.get_da_cleared_demand(h, bus_id) or 0.0)
#                     for h in self.timeline.day_ahead_market.lmps
#                 )
#     # =====================================================
#     # LOAD SETTLEMENT
#     # =====================================================
#
#     def load_settlement(self):
#         """
#         For ELASTIC buses (bid-covered):
#             cost = sum over hours of  cleared_demand[bus_id][hour] * LMP[bus_id][hour]
#
#         For INELASTIC buses (no bid):
#             cost = sum over hours of  bus.pd * LMP[bus_id][hour]
#
#         This is the correct treatment: elastic load only pays for what
#         actually cleared, not for the full bid quantity.
#         """
#
#         for bus in self.timeline.case.buses.values():
#
#             cost = 0.0
#
#             for hour, lmp_dict in self.timeline.day_ahead_market.lmps.items():
#
#                 lmp = lmp_dict.get(bus.bus_id, 0.0)
#
#                 # check if this bus cleared elastically this hour
#                 cleared = self.timeline.get_da_cleared_demand(hour, bus.bus_id)
#
#                 if cleared is not None:
#                     # elastic bus: bill actual cleared quantity
#                     mw = cleared
#                 else:
#                     # inelastic bus: bill fixed load (bus.pd)
#                     mw = bus.pd
#
#                 cost += mw * lmp
#
#             if cost > 0.0:
#                 self.load_cost[bus.bus_id] = cost
#
#     # =====================================================
#     # CONGESTION SETTLEMENT
#     # =====================================================
#
#     def congestion_settlement(self):
#         """
#         Real congestion rent:
#             CR = sum_buses(load_payment) - sum_generators(energy_revenue)
#
#         This is the standard identity: in a competitive market without
#         losses, congestion rent exactly equals the surplus of load
#         payments over generator revenues. It accrues to the ISO/TSO
#         and is used to fund FTR payouts.
#         """
#
#         total_load_payment = sum(self.load_cost.values())
#         total_gen_revenue  = sum(self.total_revenue.values())
#
#         self.total_congestion_rent = max(
#             0.0,
#             total_load_payment - total_gen_revenue,
#         )
#
#     # =====================================================
#     # FTR SETTLEMENT
#     # =====================================================
#
#     def ftr_settlement(self):
#         # Placeholder -- FTR payouts based on nodal price differences
#         # will be implemented when FTRAuction is built out.
#         self.total_ftr_payouts = 0.0
#
#     # =====================================================
#     # VIRTUAL TRADER SETTLEMENT
#     # =====================================================
#
#     def virtual_settlement(self):
#         """
#         For every VirtualTrader registered on the timeline's case,
#         populate each position with the actual average DA and RT LMP
#         at its bus, then call settle_virtuals() to compute PnL.
#
#         DA price  = average LMP across all DA hours at that bus.
#         RT price  = average LMP across all RT intervals at that bus.
#
#         This replaces the old approach of manually passing da_price /
#         rt_price to add_inc() / add_dec() -- prices now come from
#         actual market results.
#         """
#
#         # virtual traders are stored on the MarketSimulation, not on
#         # the timeline directly. We access them via timeline.settlement_results
#         # or, more directly, require the caller to pass virtual_traders.
#         # Since SettlementEngine only holds a reference to timeline, we
#         # expose a method that MarketSimulation calls explicitly, or store
#         # virtual_traders on the timeline at registration time.
#         #
#         # For now: this is a no-op stub that gets filled by
#         # settle_virtual_traders(virtual_traders) called from MarketSimulation.
#         pass
#
#     # settlement.py — settle_virtual_traders fix
#
#     def settle_virtual_traders(self, virtual_traders):
#         """
#         Populate actual DA/RT prices into each VirtualTrader's
#         positions, then compute and settle their PnL.
#         """
#         for trader in virtual_traders.values():
#
#             # skip participants that aren't virtual traders
#             # (e.g. CongestionTrader was here before — now removed)
#             if not hasattr(trader, "settle_virtuals"):
#                 continue
#
#             buses_in_portfolio = {pos["bus"] for pos in trader.virtual_positions}
#
#             for bus_id in buses_in_portfolio:
#                 da_lmp = self.timeline.average_da_lmp(bus_id)
#                 rt_lmp = self.timeline.average_rt_lmp(bus_id)
#                 trader.populate_prices(bus=bus_id, da_price=da_lmp, rt_price=rt_lmp)
#
#             pnl = trader.settle_virtuals()
#
#             self.participant_pnl[f"VIRT_{trader.participant_id}"] = pnl
#
#     # =====================================================
#     # PnL SUMMARY
#     # =====================================================
#
#     def compute_pnl(self):
#         """
#         Build participant_pnl from generator revenues and load costs.
#         Virtual trader PnL is populated by settle_virtual_traders().
#         """
#
#         for gen_id, revenue in self.total_revenue.items():
#             self.participant_pnl[f"GEN_{gen_id}"] = revenue
#
#         for bus_id, cost in self.load_cost.items():
#             self.participant_pnl[f"LOAD_{bus_id}"] = -cost
#
#     # =====================================================
#     # REVENUE ADEQUACY
#     # =====================================================
#
#     def revenue_adequacy_check(self):
#         """
#         The ISO is revenue-adequate if congestion rent >= FTR payouts.
#         """
#         return self.total_congestion_rent >= self.total_ftr_payouts
#
#     # =====================================================
#     # SUMMARY
#     # =====================================================
#
#     def summary(self):
#
#         print("\n" + "=" * 80)
#         print("SETTLEMENT")
#         print("=" * 80)
#
#         print("Generator Revenue (DA / RT / TOTAL):")
#         print("-" * 80)
#
#         for gen_id in self.timeline.generator_ids:
#             da    = self.da_revenue.get(gen_id, 0.0)
#             rt    = self.rt_revenue.get(gen_id, 0.0)
#             total = self.total_revenue.get(gen_id, 0.0)
#             print(
#                 f"  Gen {gen_id:2d} | "
#                 f"DA={da:12.2f} | "
#                 f"RT={rt:12.2f} | "
#                 f"TOTAL={total:12.2f}"
#             )
#
#         print("\nLoad Costs:")
#         print("-" * 80)
#
#         for bus_id, cost in self.load_cost.items():
#             print(f"  Load Bus {bus_id:2d} | Cost={cost:12.2f}")
#
#         print(f"\nCongestion Rent  : {self.total_congestion_rent:12.2f}")
#         print(f"FTR Payouts      : {self.total_ftr_payouts:12.2f}")
#         print(f"Revenue Adequate : {self.revenue_adequacy_check()}")
#
#         print("\nParticipant PnL:")
#         print("-" * 80)
#
#         for name, pnl in self.participant_pnl.items():
#             print(f"  {name:20s} | PnL={pnl:12.2f}")
#
#         print("=" * 80)