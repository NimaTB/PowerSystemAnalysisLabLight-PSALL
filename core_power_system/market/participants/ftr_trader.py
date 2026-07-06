"""
ftr_trader.py

Financial Transmission Rights Trader
"""

from core_power_system.market.participants.market_participant import (
    MarketParticipant,
)


class FTRTrader(
    MarketParticipant
):

    def __init__(
        self,
        participant_id,
        name,
        capital=1_000_000,
    ):

        super().__init__(
            participant_id,
            name,
        )

        self.cash = capital

        self.ftr_pnl = 0.0

    # =====================================================
    # BUY FTR
    # =====================================================

    def buy_ftr(
        self,
        source_bus,
        sink_bus,
        mw,
        clearing_price=0.0,
    ):

        position = {

            "source": source_bus,
            "sink": sink_bus,
            "mw": mw,
            "auction_price": clearing_price,
        }

        self.add_ftr(position)

        self.cash -= clearing_price

    # =====================================================
    # SETTLEMENT
    # =====================================================

    def settle_ftr(
        self,
        amount,
        description="FTR Settlement",
    ):

        self.ftr_pnl += amount

        self.settle(
            amount,
            description,
        )

    # =====================================================
    # VALUATION
    # =====================================================

    def portfolio_value(
        self,
        market_model,
    ):

        total = 0.0

        values = []

        for pos in self.ftr_positions:

            value = market_model.ftr_value(
                pos["source"],
                pos["sink"],
                pos["mw"],
            )

            values.append(value)

            total += value

        return {
            "total": total,
            "individual": values,
        }

    # =====================================================
    # MARKET SCAN
    # =====================================================

    def scan_market(
        self,
        market_model,
        top_n=20,
        mw=100,
    ):

        return market_model.best_ftrs(
            mw=mw,
            top_n=top_n,
        )

    # =====================================================
    # REPORT
    # =====================================================

    def summary(
        self,
        market_model=None,
    ):

        super().summary()

        print(
            "FTR Positions :",
            len(
                self.ftr_positions
            ),
        )

        print(
            "FTR PnL       :",
            round(
                self.ftr_pnl,
                2,
            ),
        )

        if market_model is None:
            return

        print()

        for pos in self.ftr_positions:

            value = market_model.ftr_value(
                pos["source"],
                pos["sink"],
                pos["mw"],
            )

            print(
                f"{pos['source']} -> "
                f"{pos['sink']} | "
                f"{pos['mw']} MW | "
                f"{value:.2f}"
            )

        print()

        print(
            "Portfolio Value:",
            self.portfolio_value(
                market_model
            )["total"]
        )


if __name__ == "__main__":

    # --------------------------------------------------
    # MINIMAL STUBS
    # replaces MarketModel and CongestionAnalyzer
    # --------------------------------------------------

    class _MarketModel:
        """Stub: returns a fixed LMP spread for any path."""

        def ftr_value(self, source, sink, mw):
            # LMP spread: sink premium = $8/MWh over source
            lmp = {1: 30.0, 5: 30.0, 9: 38.0, 14: 42.0, 17: 45.0}
            lmp_src  = lmp.get(source, 35.0)
            lmp_sink = lmp.get(sink,   43.0)
            return mw * (lmp_sink - lmp_src)

        def best_ftrs(self, mw=100, top_n=3):
            return [
                {"source": 1,  "sink": 14, "mw": mw, "value": mw * 12.0},
                {"source": 5,  "sink": 17, "mw": mw, "value": mw *  9.0},
                {"source": 9,  "sink": 14, "mw": mw, "value": mw *  4.0},
            ][:top_n]

    class _CongestionAnalyzer:
        """Stub: reports fixed line loadings and PTDF sensitivities."""

        def loading_report(self):
            return [
                {"branch_id":  7, "loading": 0.98},
                {"branch_id":  8, "loading": 0.91},
                {"branch_id": 17, "loading": 0.85},
                {"branch_id": 24, "loading": 0.60},
                {"branch_id": 33, "loading": 0.42},
            ]

        def critical_buses(self, line_id):
            # Returns (source_bus, sink_bus) most sensitive to line_id
            return {
                7:  (3,  11),
                8:  (4,  12),
                17: (9,  17),
                24: (14, 15),
                33: (19, 20),
            }.get(line_id, (1, 14))

    market_model        = _MarketModel()
    congestion_analyzer = _CongestionAnalyzer()

    # ==========================================================
    # FTR TRADER
    # ==========================================================

    print("\n" + "=" * 60)
    print("FTRTrader — Method Runner")
    print("=" * 60)

    ftr = FTRTrader(
        participant_id="FTR-001",
        name="GridHedge Capital",
        capital=500_000,
    )

    # --------------------------------------------------
    # [1] buy_ftr
    # --------------------------------------------------

    print("\n[1] buy_ftr()")

    ftr.buy_ftr(source_bus=1,  sink_bus=14, mw=100.0, clearing_price=800.0)
    ftr.buy_ftr(source_bus=5,  sink_bus=17, mw= 80.0, clearing_price=600.0)
    ftr.buy_ftr(source_bus=9,  sink_bus=14, mw= 50.0, clearing_price=250.0)

    assert len(ftr.ftr_positions) == 3
    assert abs(ftr.cash - (500_000.0 - 800.0 - 600.0 - 250.0)) < 1e-9

    print(f"    ftr_positions   : {len(ftr.ftr_positions)}  ✓")
    print(f"    cash after buys : {ftr.cash:,.2f}  ✓")

    for pos in ftr.ftr_positions:
        print(f"    {pos['source']} → {pos['sink']}  "
              f"{pos['mw']:.0f} MW  auction=${pos['auction_price']:.2f}")

    # --------------------------------------------------
    # [2] settle_ftr
    # --------------------------------------------------

    print("\n[2] settle_ftr()")

    # After DA clearing: Bus1→Bus14 spread = $12/MWh × 100 MW = $1,200/h
    payout_1 = 100.0 * 12.0
    ftr.settle_ftr(payout_1, "FTR Settlement Bus1→Bus14")

    payout_2 = 80.0 * 9.0
    ftr.settle_ftr(payout_2, "FTR Settlement Bus5→Bus17")

    # Bus9→Bus14 spread turned negative this hour
    payout_3 = 50.0 * (-2.0)
    ftr.settle_ftr(payout_3, "FTR Settlement Bus9→Bus14")

    total_ftr_pnl = payout_1 + payout_2 + payout_3

    assert abs(ftr.ftr_pnl - total_ftr_pnl) < 1e-9
    print(f"    ftr_pnl : {ftr.ftr_pnl:,.2f}  ✓  "
          f"({payout_1:.0f} + {payout_2:.0f} + {payout_3:.0f})")

    # --------------------------------------------------
    # [3] portfolio_value
    # --------------------------------------------------

    print("\n[3] portfolio_value()")

    pv = ftr.portfolio_value(market_model)

    expected_values = [
        market_model.ftr_value(pos["source"], pos["sink"], pos["mw"])
        for pos in ftr.ftr_positions
    ]
    expected_total = sum(expected_values)

    assert abs(pv["total"] - expected_total) < 1e-9
    assert len(pv["individual"]) == 3

    print(f"    total portfolio value : {pv['total']:,.2f}  ✓")
    for i, (pos, val) in enumerate(
        zip(ftr.ftr_positions, pv["individual"])
    ):
        print(f"    position {i+1}: "
              f"{pos['source']}→{pos['sink']}  {pos['mw']:.0f} MW  "
              f"value=${val:,.2f}")

    # --------------------------------------------------
    # [4] scan_market
    # --------------------------------------------------

    print("\n[4] scan_market()")

    opportunities = ftr.scan_market(market_model, top_n=3, mw=100)

    assert len(opportunities) == 3
    print(f"    top {len(opportunities)} FTR opportunities:")

    for opp in opportunities:
        print(f"    {opp['source']} → {opp['sink']}  "
              f"{opp['mw']:.0f} MW  value=${opp['value']:,.2f}")

    # --------------------------------------------------
    # [5] summary
    # --------------------------------------------------

    print("\n[5] summary()")
    ftr.summary(market_model=market_model)
