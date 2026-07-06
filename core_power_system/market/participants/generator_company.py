"""
generator_company_m.py
"""

from core_power_system.market.participants.market_participant import (
    MarketParticipant,
)


class GeneratorCompany(
    MarketParticipant
):

    def __init__(
        self,
        participant_id,
        name,
    ):

        super().__init__(
            participant_id,
            name,
        )

        #
        # owned generators
        #

        self.generator_buses = []

        #
        # offer curves
        #

        self.energy_offers = {}

        self.startup_costs = {}

        self.no_load_costs = {}

        #
        # accounting
        #

        self.da_revenue = 0.0

        self.rt_revenue = 0.0

        self.energy_revenue = 0.0

        self.production_cost = 0.0

        self.energy_mwh = 0.0

    # ==================================================
    # GENERATORS
    # ==================================================

    def add_generator(
        self,
        bus_id,
    ):

        self.generator_buses.append(
            bus_id
        )

    # ==================================================
    # OFFERS
    # ==================================================

    def set_offer_curve(
        self,
        bus_id,
        blocks,
    ):
        """
        Example:

        [
            (100,20),
            (100,25),
            (200,40)
        ]
        """

        self.energy_offers[
            bus_id
        ] = blocks

    def offer(
        self,
        bus_id,
    ):

        if bus_id not in self.energy_offers:
            return None

        return self.energy_offers[
            bus_id
        ]

    # ==================================================
    # DAY AHEAD
    # ==================================================

    def settle_da_energy(
        self,
        bus_id,
        mw,
        lmp,
        hours=1.0,
    ):

        revenue = (
            mw
            * lmp
            * hours
        )

        self.da_revenue += revenue

        self.energy_revenue += revenue

        self.energy_mwh += (
            mw * hours
        )

        self.settle(
            revenue,
            f"DA Energy Bus {bus_id}",
        )

        return revenue

    # ==================================================
    # REAL TIME
    # ==================================================

    def settle_rt_energy(
        self,
        bus_id,
        mw,
        lmp,
        hours=0.25,
    ):

        revenue = (
            mw
            * lmp
            * hours
        )

        self.rt_revenue += revenue

        self.energy_revenue += revenue

        self.energy_mwh += (
            mw * hours
        )

        self.settle(
            revenue,
            f"RT Energy Bus {bus_id}",
        )

        return revenue

    # ==================================================
    # COSTS
    # ==================================================

    def add_production_cost(
        self,
        cost,
    ):

        self.production_cost += cost

        self.cash -= cost

        self.realized_pnl -= cost

    # ==================================================
    # PROFIT
    # ==================================================

    def gross_margin(self):

        return (
            self.energy_revenue
            - self.production_cost
        )

    # ==================================================
    # REPORT
    # ==================================================

    def summary(self):

        super().summary()

        print(
            "Generators      :",
            self.generator_buses,
        )

        print(
            "DA Revenue      :",
            round(self.da_revenue, 2),
        )

        print(
            "RT Revenue      :",
            round(self.rt_revenue, 2),
        )

        print(
            "Total Revenue   :",
            round(self.energy_revenue, 2),
        )

        print(
            "Prod Cost       :",
            round(self.production_cost, 2),
        )

        print(
            "Gross Margin    :",
            round(
                self.gross_margin(),
                2,
            ),
        )


if __name__ == "__main__":

    # --------------------------------------------------
    # [0] BUILD GENCO
    # --------------------------------------------------

    genco = GeneratorCompany(
        participant_id="GEN-001",
        name="Northern Power Co",
    )

    print("\n" + "=" * 50)
    print("GeneratorCompany — Method Runner")
    print("=" * 50)

    # --------------------------------------------------
    # [1] add_generator
    # --------------------------------------------------

    print("\n[1] add_generator()")

    genco.add_generator(1)
    genco.add_generator(3)
    genco.add_generator(8)

    assert genco.generator_buses == [1, 3, 8]
    print(f"    generator_buses = {genco.generator_buses}  ✓")

    # --------------------------------------------------
    # [2] set_offer_curve / offer
    # --------------------------------------------------

    print("\n[2] set_offer_curve() / offer()")

    genco.set_offer_curve(1, blocks=[
        (100.0, 20.0),   # 100 MW at $20/MWh  baseload
        (100.0, 35.0),   # 100 MW at $35/MWh  mid-merit
        ( 50.0, 55.0),   #  50 MW at $55/MWh  peaker
    ])

    genco.set_offer_curve(3, blocks=[
        (80.0, 40.0),
        (40.0, 60.0),
    ])

    assert genco.offer(1) == [(100.0, 20.0), (100.0, 35.0), (50.0, 55.0)]
    assert genco.offer(3) == [(80.0, 40.0), (40.0, 60.0)]
    assert genco.offer(8) is None     # registered but no curve set yet
    assert genco.offer(99) is None    # bus not registered at all

    print(f"    offer(1)  = {genco.offer(1)}  ✓")
    print(f"    offer(3)  = {genco.offer(3)}  ✓")
    print(f"    offer(8)  = {genco.offer(8)}  ✓  (no curve set → None)")
    print(f"    offer(99) = {genco.offer(99)}  ✓  (unknown bus → None)")

    # --------------------------------------------------
    # [3] settle_da_energy
    # --------------------------------------------------

    print("\n[3] settle_da_energy()")

    # Bus 1: 200 MW cleared at $45/MWh for 1 hour
    rev_da = genco.settle_da_energy(bus_id=1, mw=200.0, lmp=45.0, hours=1.0)

    assert abs(rev_da              - 9000.0) < 1e-9
    assert abs(genco.da_revenue    - 9000.0) < 1e-9
    assert abs(genco.energy_revenue - 9000.0) < 1e-9
    assert abs(genco.energy_mwh    -  200.0) < 1e-9
    assert abs(genco.cash          - 9000.0) < 1e-9

    print(f"    da_revenue      = {genco.da_revenue:.2f}  ✓  (200 MW × $45 × 1h)")
    print(f"    energy_mwh      = {genco.energy_mwh:.2f}  ✓")
    print(f"    cash            = {genco.cash:.2f}  ✓")

    # Bus 3: 80 MW cleared at $45/MWh for 1 hour
    rev_da2 = genco.settle_da_energy(bus_id=3, mw=80.0, lmp=45.0, hours=1.0)

    assert abs(rev_da2             - 3600.0)  < 1e-9
    assert abs(genco.da_revenue    - 12600.0) < 1e-9
    assert abs(genco.energy_mwh    -  280.0)  < 1e-9

    print(f"    da_revenue (cumulative) = {genco.da_revenue:.2f}  ✓")

    # --------------------------------------------------
    # [4] settle_rt_energy
    # --------------------------------------------------

    print("\n[4] settle_rt_energy()")

    # RT interval: 80 MW at $52/MWh for 15 min (0.25h)
    rev_rt = genco.settle_rt_energy(bus_id=1, mw=80.0, lmp=52.0, hours=0.25)

    expected_rt = 80.0 * 52.0 * 0.25   # 1040.0

    assert abs(rev_rt           - expected_rt)             < 1e-9
    assert abs(genco.rt_revenue - expected_rt)             < 1e-9
    assert abs(genco.energy_revenue - (12600.0 + 1040.0)) < 1e-9
    assert abs(genco.energy_mwh     - (280.0 + 20.0))     < 1e-9

    print(f"    rt_revenue  = {genco.rt_revenue:.2f}  ✓  (80 MW × $52 × 0.25h)")
    print(f"    energy_mwh  = {genco.energy_mwh:.2f} ✓  (280 + 20 MWh)")

    # --------------------------------------------------
    # [5] add_production_cost
    # --------------------------------------------------

    print("\n[5] add_production_cost()")

    # GenCo-A dispatches 200 MW block 1 ($20) + block 2 ($35)
    # cost = 100×20 + 100×35 = 2000 + 3500 = 5500
    genco.add_production_cost(2000.0)
    genco.add_production_cost(3500.0)

    assert abs(genco.production_cost - 5500.0) < 1e-9

    # cash = 9000 (DA bus1) + 3600 (DA bus3) + 1040 (RT) - 5500 (cost)
    expected_cash = 9000.0 + 3600.0 + 1040.0 - 5500.0
    assert abs(genco.cash - expected_cash) < 1e-9

    print(f"    production_cost = {genco.production_cost:.2f}  ✓  (100×$20 + 100×$35)")
    print(f"    cash after cost = {genco.cash:.2f}  ✓")

    # --------------------------------------------------
    # [6] gross_margin
    # --------------------------------------------------

    print("\n[6] gross_margin()")

    expected_margin = (9000.0 + 3600.0 + 1040.0) - 5500.0
    assert abs(genco.gross_margin() - expected_margin) < 1e-9

    print(f"    energy_revenue  = {genco.energy_revenue:.2f}")
    print(f"    production_cost = {genco.production_cost:.2f}")
    print(f"    gross_margin()  = {genco.gross_margin():.2f}  ✓")

    # edge case: fresh genco with no activity
    fresh = GeneratorCompany("GEN-X", "Empty Co")
    assert fresh.gross_margin() == 0.0
    print(f"    gross_margin() with no trades = {fresh.gross_margin():.2f}  ✓")

    # --------------------------------------------------
    # [7] summary
    # --------------------------------------------------

    print("\n[7] summary()")
    genco.summary()

    # --------------------------------------------------
    # DONE
    # --------------------------------------------------

    print("\n" + "=" * 50)
    print("All checks passed ✓")
    print("=" * 50)