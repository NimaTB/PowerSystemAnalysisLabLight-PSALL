"""
congestion_trader.py

Constraint trader.

Focus:
    Predict congestion
    Trade transmission constraints
"""

from core_power_system.market.participants.market_participant import (
    MarketParticipant,
)


class CongestionTrader(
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

        self.constraint_views = []

        self.congestion_pnl = 0.0

    # =====================================================
    # ADD VIEW
    # =====================================================

    def add_constraint_view(
        self,
        line_id,
        probability,
        direction=1,
    ):

        self.constraint_views.append(
            {
                "line": line_id,
                "probability": probability,
                "direction": direction,
            }
        )

    # =====================================================
    # SETTLEMENT
    # =====================================================

    def settle_congestion_trade(
        self,
        amount,
        description="Congestion Trade",
    ):

        self.congestion_pnl += amount

        self.settle(
            amount,
            description,
        )

    # =====================================================
    # ANALYTICS
    # =====================================================

    def rank_constraints(
        self,
        congestion_analyzer,
    ):

        ranking = []

        for line in congestion_analyzer.loading_report():

            ranking.append(
                (
                    line["branch_id"],
                    line["loading"],
                )
            )

        ranking.sort(
            key=lambda x: x[1],
            reverse=True,
        )

        return ranking

    def find_best_buses(
        self,
        congestion_analyzer,
        line_id,
    ):

        return congestion_analyzer.critical_buses(
            line_id
        )

    # =====================================================
    # REPORT
    # =====================================================

    def summary(
        self,
        congestion_analyzer=None,
    ):

        super().summary()

        print(
            "Congestion PnL :",
            round(
                self.congestion_pnl,
                2,
            ),
        )

        if congestion_analyzer is None:
            return

        print()
        print("Constraint Ranking")

        for edge, loading in self.rank_constraints(
            congestion_analyzer
        ):

            print(
                f"Line {edge:3d}"
                f" | {loading*100:8.2f}%"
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
    # CONGESTION TRADER
    # ==========================================================

    print("\n" + "=" * 60)
    print("CongestionTrader — Method Runner")
    print("=" * 60)

    cong = CongestionTrader(
        participant_id="CONG-001",
        name="ConstraintAlpha LLC",
    )

    # --------------------------------------------------
    # [1] add_constraint_view
    # --------------------------------------------------

    print("\n[1] add_constraint_view()")

    cong.add_constraint_view(line_id=7,  probability=0.90, direction=1)
    cong.add_constraint_view(line_id=8,  probability=0.75, direction=1)
    cong.add_constraint_view(line_id=17, probability=0.60, direction=-1)

    assert len(cong.constraint_views) == 3
    print(f"    constraint_views : {len(cong.constraint_views)}  ✓")

    for cv in cong.constraint_views:
        print(f"    line={cv['line']}  "
              f"prob={cv['probability']:.0%}  "
              f"dir={cv['direction']:+d}")

    # --------------------------------------------------
    # [2] rank_constraints
    # --------------------------------------------------

    print("\n[2] rank_constraints()")

    ranking = cong.rank_constraints(congestion_analyzer)

    assert len(ranking) == 5
    assert ranking[0][1] >= ranking[1][1]   # sorted descending

    print(f"    Ranked {len(ranking)} constraints (highest loading first):")
    for branch_id, loading in ranking:
        print(f"    Branch {branch_id:3d} : {loading*100:.1f}%")

    # --------------------------------------------------
    # [3] find_best_buses
    # --------------------------------------------------

    print("\n[3] find_best_buses()")

    for line_id in [7, 8, 17]:
        src, snk = cong.find_best_buses(congestion_analyzer, line_id)
        print(f"    Line {line_id}: best buses = {src} → {snk}")

    # --------------------------------------------------
    # [4] settle_congestion_trade
    # --------------------------------------------------

    print("\n[4] settle_congestion_trade()")

    # Trader was right about line 7 congestion: INC@Bus3, DEC@Bus11
    # 50 MW × ($42 - $30) = $600 profit
    cong.settle_congestion_trade( 600.0, "INC@3 / DEC@11 line-7 congestion")

    # Was wrong about line 17: lost $200
    cong.settle_congestion_trade(-200.0, "INC@9 / DEC@17 wrong direction")

    assert abs(cong.congestion_pnl - 400.0) < 1e-9
    assert abs(cong.cash           - 400.0) < 1e-9

    print(f"    congestion_pnl : {cong.congestion_pnl:,.2f}  ✓")
    print(f"    cash           : {cong.cash:,.2f}  ✓")

    # --------------------------------------------------
    # [5] summary
    # --------------------------------------------------

    print("\n[5] summary()")
    cong.summary(congestion_analyzer=congestion_analyzer)