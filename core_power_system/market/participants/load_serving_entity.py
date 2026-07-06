"""
load_serving_entity.py

LoadServingEntity stores demand bids as PROPORTIONS of base bus.pd
internally, so bid quantities automatically scale with CaseProfile's
hourly bus.pd variation.

External API (set_bid) still accepts absolute MW values, which are
the most natural way to specify bids. Conversion to proportions is
done either:
  - explicitly via to_proportional(bus_id, base_pd), or
  - automatically by MarketSimulation after all participants are
    registered (it holds the case and knows each bus's base pd).
"""

from core_power_system.market.participants.market_participant import (
    MarketParticipant,
)


class LoadServingEntity(MarketParticipant):

    def __init__(self, participant_id, name):

        super().__init__(participant_id, name)

        self.load_buses = []

        # { bus_id -> [(proportion, price), ...] }
        # Stored as proportions of base bus.pd (0, 1].
        # set_bid() initially stores absolute MW; call
        # to_proportional() or MarketSimulation._finalize_bids()
        # to convert before running any solve.
        self.energy_bids = {}

        # tracks whether bids have been converted to proportions
        self._bids_proportional = {}    # { bus_id -> bool }

        # accounting
        self.da_cost     = 0.0
        self.rt_cost     = 0.0
        self.energy_cost = 0.0
        self.energy_mwh  = 0.0

    # ==================================================
    # LOADS
    # ==================================================

    def add_load_bus(self, bus_id):
        self.load_buses.append(bus_id)

    # ==================================================
    # DEMAND BID
    # ==================================================

    def set_bid(self, bus_id, blocks):
        """
        Set a block demand bid for a single bus.

        Parameters
        ----------
        bus_id : bus_id
        blocks : list[(mw_or_proportion, price)]
            Each block is (quantity, willingness-to-pay in $/MWh).
            Quantity may be either:
              - absolute MW  (if to_proportional() hasn't been called yet)
              - proportion   (fraction of bus.pd, 0..1]

        Example
        -------
        lse.set_bid(4, blocks=[(80, 50), (60, 25)])   # absolute MW
        lse.set_bid(4, blocks=[(0.7, 50), (0.3, 25)]) # proportions
        """
        self.energy_bids[bus_id] = list(blocks)
        self._bids_proportional[bus_id] = False

    def to_proportional(self, bus_id, base_pd):
        """
        Convert this bus's bid blocks from absolute MW to proportions
        of base_pd. Safe to call multiple times (idempotent after first
        conversion).

        Parameters
        ----------
        bus_id  : bus_id
        base_pd : float
            The bus's base (case-level) pd value at the time bids
            were submitted. Typically case.buses[bus_id].pd.

        Raises
        ------
        ValueError
            If base_pd <= 0 (can't compute a proportion).
        KeyError
            If no bid has been set for bus_id.
        """

        if bus_id not in self.energy_bids:
            raise KeyError(
                f"No bid set for bus {bus_id} on {self.name}."
            )

        if self._bids_proportional.get(bus_id, False):
            return   # already converted, skip

        if base_pd <= 0.0:
            raise ValueError(
                f"Cannot convert bid for bus {bus_id} to proportions: "
                f"base_pd={base_pd} <= 0."
            )

        self.energy_bids[bus_id] = [
            (mw / base_pd, price)
            for mw, price in self.energy_bids[bus_id]
        ]

        self._bids_proportional[bus_id] = True

    def bid(self, bus_id):
        """
        Return this LSE's bid blocks for a bus (proportions if
        converted, absolute MW otherwise), or None if no bid set.
        """
        return self.energy_bids.get(bus_id, None)

    def is_proportional(self, bus_id):
        """Return True if this bus's bids are stored as proportions."""
        return self._bids_proportional.get(bus_id, False)

    # ==================================================
    # PROPORTIONAL BID ALLOCATION
    # ==================================================

    def allocate_bid_proportional(self, case, blocks):
        """
        Split a total-MW block bid proportionally across this LSE's
        load_buses, weighted by each bus's current bus.pd share,
        then immediately convert to proportions.
        """

        if not self.load_buses:
            raise ValueError(
                f"{self.name}: no load_buses registered."
            )

        bus_pd = {
            bus_id: case.buses[bus_id].pd
            for bus_id in self.load_buses
        }

        total_pd = sum(bus_pd.values())

        if total_pd <= 0.0:
            raise ValueError(
                f"{self.name}: all load_buses have pd == 0."
            )

        for bus_id, pd in bus_pd.items():
            share = pd / total_pd
            # compute absolute MW per bus then immediately convert
            bus_blocks_mw = [(mw * share, price) for mw, price in blocks]
            self.energy_bids[bus_id] = bus_blocks_mw
            self._bids_proportional[bus_id] = False
            # convert to proportions
            self.to_proportional(bus_id, pd)

    # ==================================================
    # SETTLEMENT
    # ==================================================

    def settle_da_load(self, bus_id, mw, lmp, hours=1.0):

        cost = mw * lmp * hours
        self.da_cost     += cost
        self.energy_cost += cost
        self.energy_mwh  += mw * hours
        self.settle(-cost, f"DA Load Bus {bus_id}")
        return cost

    def settle_rt_load(self, bus_id, mw, lmp, hours=0.25):

        cost = mw * lmp * hours
        self.rt_cost     += cost
        self.energy_cost += cost
        self.energy_mwh  += mw * hours
        self.settle(-cost, f"RT Load Bus {bus_id}")
        return cost

    def average_price(self):
        if self.energy_mwh <= 0:
            return 0.0
        return self.energy_cost / self.energy_mwh

    # ==================================================
    # SUMMARY
    # ==================================================

    def summary(self):

        super().summary()

        print("Load Buses      :", self.load_buses)
        print("DA Cost         :", round(self.da_cost, 2))
        print("RT Cost         :", round(self.rt_cost, 2))
        print("Total Cost      :", round(self.energy_cost, 2))
        print("Energy MWh      :", round(self.energy_mwh, 2))
        print("Average Price   :", round(self.average_price(), 2))


# if __name__ == "__main__":

    # # --------------------------------------------------
    # # MINIMAL STUB — replaces PowerSystemCase for testing
    # # --------------------------------------------------
    #
    # class _Bus:
    #     def __init__(self, bus_id, pd):
    #         self.bus_id = bus_id
    #         self.pd     = pd
    #
    # class _Case:
    #     def __init__(self):
    #         self.buses = {
    #             4:  _Bus(4,  80.0),
    #             5:  _Bus(5,  40.0),
    #             9:  _Bus(9, 120.0),
    #         }
    #
    # case = _Case()
    #
    # # --------------------------------------------------
    # # BUILD LSE
    # # --------------------------------------------------
    #
    # lse = LoadServingEntity(
    #     participant_id="LSE-001",
    #     name="Metro Load",
    # )
    #
    # print("\n" + "=" * 50)
    # print("LoadServingEntity — Method Runner")
    # print("=" * 50)
    #
    # # --------------------------------------------------
    # # [1] add_load_bus
    # # --------------------------------------------------
    #
    # print("\n[1] add_load_bus()")
    #
    # lse.add_load_bus(4)
    # lse.add_load_bus(5)
    # lse.add_load_bus(9)
    #
    # assert lse.load_buses == [4, 5, 9]
    # print(f"    load_buses = {lse.load_buses}  ✓")
    #
    # # --------------------------------------------------
    # # [2] set_bid / bid
    # # --------------------------------------------------
    #
    # print("\n[2] set_bid() / bid()")
    #
    # lse.set_bid(4, blocks=[(80.0, 60.0), (40.0, 30.0)])
    # lse.set_bid(5, blocks=[(40.0, 55.0)])
    #
    # assert lse.bid(4) == [(80.0, 60.0), (40.0, 30.0)]
    # assert lse.bid(5) == [(40.0, 55.0)]
    # assert lse.bid(99) is None          # bus with no bid
    #
    # print(f"    bid(4)  = {lse.bid(4)}  ✓")
    # print(f"    bid(5)  = {lse.bid(5)}  ✓")
    # print(f"    bid(99) = {lse.bid(99)}  ✓  (returns None)")
    #
    # # --------------------------------------------------
    # # [3] allocate_bid_proportional
    # # --------------------------------------------------
    #
    # print("\n[3] allocate_bid_proportional()")
    #
    # # pd: bus4=80, bus5=40, bus9=120 → total=240
    # # shares: bus4=1/3, bus5=1/6, bus9=1/2
    # # blocks: [(120, 50), (60, 25)]
    #
    # lse2 = LoadServingEntity("LSE-002", "Suburbs Load")
    # lse2.add_load_bus(4)
    # lse2.add_load_bus(5)
    # lse2.add_load_bus(9)
    #
    # lse2.allocate_bid_proportional(
    #     case,
    #     blocks=[(120.0, 50.0), (60.0, 25.0)],
    # )
    #
    # total_pd = 80.0 + 40.0 + 120.0     # 240 MW
    #
    # for bus_id in [4, 5, 9]:
    #     share      = case.buses[bus_id].pd / total_pd
    #     allocated  = lse2.bid(bus_id)
    #     assert allocated is not None, f"Bus {bus_id} has no bid"
    #
    #     for b, (mw, price) in enumerate(allocated):
    #         expected_mw    = [120.0, 60.0][b] * share
    #         expected_price = [50.0,  25.0][b]
    #         assert abs(mw    - expected_mw)    < 1e-9, f"mw mismatch bus {bus_id} block {b}"
    #         assert abs(price - expected_price) < 1e-9, f"price mismatch"
    #
    #     print(f"    bid({bus_id}) = {[(round(mw,2), p) for mw, p in allocated]}  ✓")
    #
    # # --------------------------------------------------
    # # [4] Error cases for allocate_bid_proportional
    # # --------------------------------------------------
    #
    # print("\n[4] allocate_bid_proportional() — error cases")
    #
    # lse_no_buses = LoadServingEntity("LSE-X", "No Buses")
    # try:
    #     lse_no_buses.allocate_bid_proportional(case, blocks=[(100, 50)])
    #     assert False, "should have raised"
    # except ValueError as e:
    #     print(f"    No load_buses → ValueError  ✓  ({e})")
    #
    # class _ZeroCase:
    #     buses = {7: _Bus(7, 0.0)}
    #
    # lse_zero = LoadServingEntity("LSE-Z", "Zero PD")
    # lse_zero.add_load_bus(7)
    # try:
    #     lse_zero.allocate_bid_proportional(_ZeroCase(), blocks=[(100, 50)])
    #     assert False, "should have raised"
    # except ValueError as e:
    #     print(f"    All pd=0   → ValueError  ✓  ({e})")
    #
    # # --------------------------------------------------
    # # [5] settle_da_load
    # # --------------------------------------------------
    #
    # print("\n[5] settle_da_load()")
    #
    # cost_da = lse.settle_da_load(bus_id=4, mw=80.0, lmp=45.0, hours=1.0)
    #
    # assert abs(cost_da        - 3600.0)  < 1e-9
    # assert abs(lse.da_cost    - 3600.0)  < 1e-9
    # assert abs(lse.energy_cost - 3600.0) < 1e-9
    # assert abs(lse.energy_mwh -   80.0)  < 1e-9
    #
    # print(f"    da_cost     = {lse.da_cost:.2f}   ✓  (80 MW × $45 × 1h)")
    # print(f"    energy_mwh  = {lse.energy_mwh:.2f}  ✓")
    # print(f"    cash balance= {lse.cash:.2f}  ✓  (negative = outflow)")
    #
    # # --------------------------------------------------
    # # [6] settle_rt_load
    # # --------------------------------------------------
    #
    # print("\n[6] settle_rt_load()")
    #
    # cost_rt = lse.settle_rt_load(bus_id=4, mw=80.0, lmp=48.0, hours=0.25)
    #
    # expected_rt = 80.0 * 48.0 * 0.25   # 960.0
    #
    # assert abs(cost_rt      - expected_rt)          < 1e-9
    # assert abs(lse.rt_cost  - expected_rt)          < 1e-9
    # assert abs(lse.energy_cost - (3600.0 + 960.0)) < 1e-9
    # assert abs(lse.energy_mwh  - (80.0 + 20.0))    < 1e-9
    #
    # print(f"    rt_cost     = {lse.rt_cost:.2f}  ✓  (80 MW × $48 × 0.25h)")
    # print(f"    energy_mwh  = {lse.energy_mwh:.2f} ✓  (80 + 20 MWh)")
    #
    # # --------------------------------------------------
    # # [7] average_price
    # # --------------------------------------------------
    #
    # print("\n[7] average_price()")
    #
    # # total cost = 3600 + 960 = 4560
    # # total mwh  = 80   + 20  = 100
    # expected_avg = 4560.0 / 100.0
    #
    # assert abs(lse.average_price() - expected_avg) < 1e-9
    # print(f"    average_price() = {lse.average_price():.4f} $/MWh  ✓")
    #
    # lse_empty = LoadServingEntity("LSE-E", "Empty")
    # assert lse_empty.average_price() == 0.0
    # print(f"    average_price() with no trades = {lse_empty.average_price()}  ✓")
    #
    # # --------------------------------------------------
    # # [8] summary
    # # --------------------------------------------------
    #
    # print("\n[8] summary()")
    # lse.summary()
    #
    # # --------------------------------------------------
    # # DONE
    # # --------------------------------------------------
    #
    # print("\n" + "=" * 50)
    # print("All checks passed ✓")
    # print("=" * 50)