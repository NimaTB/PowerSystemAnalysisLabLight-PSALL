# virtual_trader.py

from core_power_system.market.participants.market_participant import MarketParticipant


# virtual_trader.py — unify attribute name
# The class uses self.positions in some places and
# settle_virtual_traders() reads self.virtual_positions.
# Pick ONE name and use it everywhere.

class VirtualTrader(MarketParticipant):

    def __init__(self, participant_id, name):
        super().__init__(participant_id, name)

        # SINGLE attribute name — used everywhere
        self.virtual_positions = []   # NOT self.positions
        self.virtual_pnl = 0.0
        self.constraint_views = []

    def add_inc(self, bus, mw, da_price=0.0, rt_price=0.0):
        self.virtual_positions.append({   # was self.positions
            "type": "INC", "bus": bus,
            "mw": mw, "da": da_price, "rt": rt_price,
        })

    def add_dec(self, bus, mw, da_price=0.0, rt_price=0.0):
        self.virtual_positions.append({   # was self.positions
            "type": "DEC", "bus": bus,
            "mw": mw, "da": da_price, "rt": rt_price,
        })

    def profit(self):
        total = 0.0
        for pos in self.virtual_positions:   # was self.positions
            mw, da, rt = pos["mw"], pos["da"], pos["rt"]
            total += mw * (da - rt) if pos["type"] == "INC" else mw * (rt - da)
        return total

    def populate_prices(self, bus, da_price, rt_price):
        for pos in self.virtual_positions:   # was self.positions
            if pos["bus"] == bus:
                pos["da"] = da_price
                pos["rt"] = rt_price

    def settle_virtuals(self):
        pnl = self.profit()
        self.virtual_pnl += pnl
        self.settle(pnl, "Virtual Settlement")
        return pnl

    def position_pnl(self, pos):
        """PnL for a single position dict."""
        mw, da, rt = pos["mw"], pos["da"], pos["rt"]
        if pos["type"] == "INC":
            return mw * (da - rt)
        return mw * (rt - da)

    # =====================================================
    # CONGESTION VIEWS  (optional analytics)
    # =====================================================

    def add_constraint_view(self, line_id, probability, direction=1):
        """
        Register a view that line `line_id` will be congested.

        Parameters
        ----------
        line_id     : branch id
        probability : float [0, 1] — confidence in congestion
        direction   : +1 (flow hits upper limit) or -1 (lower limit)
        """
        self.constraint_views.append({
            "line":        line_id,
            "probability": probability,
            "direction":   direction,
        })

    def rank_constraints(self, congestion_analyzer):
        """
        Rank all branches by loading, using a CongestionAnalyzer.
        Returns list of (branch_id, loading) sorted descending.
        """
        ranking = [
            (line["branch_id"], line["loading"])
            for line in congestion_analyzer.loading_report()
        ]
        ranking.sort(key=lambda x: x[1], reverse=True)
        return ranking

    def find_best_buses(self, congestion_analyzer, line_id):
        """
        Return the buses most sensitive to line_id (via PTDF).
        Useful for choosing INC/DEC bus locations.
        """
        return congestion_analyzer.critical_buses(line_id)

    def suggest_positions(self, congestion_analyzer, mw=50.0):
        """
        For each registered constraint view, suggest an INC/DEC
        pair that profits if the view is correct.

        Returns list of suggested positions (not yet added to self).
        """
        suggestions = []

        for view in self.constraint_views:
            critical = congestion_analyzer.critical_buses(
                view["line"]
            )
            if not critical:
                continue

            # critical_buses returns list of {bus, ptdf}
            # highest positive PTDF bus → INC (cheap source)
            # lowest (most negative) PTDF bus → DEC (expensive sink)
            sorted_by_ptdf = sorted(
                critical, key=lambda x: x["ptdf"], reverse=True
            )

            if len(sorted_by_ptdf) >= 2:
                inc_bus = sorted_by_ptdf[0]["bus"]   # most positive PTDF
                dec_bus = sorted_by_ptdf[-1]["bus"]  # most negative PTDF

                suggestions.append({
                    "line":        view["line"],
                    "probability": view["probability"],
                    "inc_bus":     inc_bus,
                    "dec_bus":     dec_bus,
                    "mw":          mw,
                    "rationale":   (
                        f"INC@{inc_bus} / DEC@{dec_bus} — "
                        f"targets line {view['line']} congestion "
                        f"(prob={view['probability']:.0%})"
                    ),
                })

        return suggestions

    def settle_congestion_trade(self, amount, description="Congestion Trade"):
        """
        Convenience method: settle a manually-computed congestion
        trade amount into cash and virtual_pnl.
        Kept for compatibility with any existing code that called
        CongestionTrader.settle_congestion_trade().
        """
        self.virtual_pnl += amount
        self.settle(amount, description)

    # =====================================================
    # REPORT
    # =====================================================

    def summary(self, congestion_analyzer=None):

        super().summary()

        print(f"Virtual PnL    : {self.virtual_pnl:,.2f}")
        print(f"Positions      : {len(self.virtual_positions)}")

        if self.virtual_positions:
            print()
            print(f"  {'Type':>4}  {'Bus':>5}  {'MW':>8}  {'DA':>10}  {'RT':>10}  {'PnL':>10}")
            print(f"  {'-'*4}  {'-'*5}  {'-'*8}  {'-'*10}  {'-'*10}  {'-'*10}")
            for pos in self.virtual_positions:
                pnl = self.position_pnl(pos)
                print(
                    f"  {pos['type']:>4}  {pos['bus']:5}  "
                    f"{pos['mw']:8.1f}  {pos['da']:10.4f}  "
                    f"{pos['rt']:10.4f}  {pnl:+10.2f}"
                )
            print(f"\n  Portfolio PnL : {self.profit():+,.2f}")

        if self.constraint_views:
            print()
            print(f"Constraint views : {len(self.constraint_views)}")
            for cv in self.constraint_views:
                print(
                    f"  Line {cv['line']:3d} | "
                    f"prob={cv['probability']:.0%} | "
                    f"dir={cv['direction']:+d}"
                )

        if congestion_analyzer is not None:
            print()
            print("Constraint ranking:")
            for branch_id, loading in self.rank_constraints(congestion_analyzer):
                match = next(
                    (v for v in self.constraint_views if v["line"] == branch_id),
                    None,
                )
                tag = (
                    f" ← view: {match['probability']:.0%}"
                    if match else ""
                )
                print(f"  Branch {branch_id:3d} : {loading*100:6.2f}%{tag}")