# ftr_analyzer.py

class FTRAnalyzer:

    def __init__(self, state, market):
        """
        state  : SolverState object
        market_old : MarketModel object
        """
        self.state = state
        self.market = market

    def value(self, source, sink, mw):
        """
        Compute FTR value using market_old model.
        """
        return self.market.ftr_value(source, sink, mw)

    def all_paths(self, mw=100):
        """
        Enumerate all possible FTR source-sink paths.
        """
        buses = list(self.state.case.buses.keys())
        paths = []

        for s in buses:
            for t in buses:
                if s == t:
                    continue

                paths.append({
                    "source": s,
                    "sink": t,
                    "mw": mw,
                    "value": self.value(s, t, mw),
                })

        return paths

    def best_longs(self, mw=100, top_n=10):
        """
        Return top N most valuable long FTRs.
        """
        return sorted(
            self.all_paths(mw),
            key=lambda x: x["value"],
            reverse=True
        )[:top_n]

    def best_shorts(self, mw=100, top_n=10):
        """
        Return top N most valuable short FTRs (negative value).
        """
        return sorted(
            self.all_paths(mw),
            key=lambda x: x["value"]
        )[:top_n]

    def portfolio_value(self, portfolio):
        """
        Compute total value of a portfolio of FTR positions.
        """
        total = 0.0
        details = []

        for p in portfolio:
            v = self.value(p["source"], p["sink"], p["mw"])
            total += v
            details.append({**p, "value": v})

        return {"total": total, "positions": details}

    def report(self, source, sink, mw=100):
        """
        Print a single FTR report.
        """
        value = self.value(source, sink, mw)

        print("\n=== FTR REPORT ===")
        print(f"{source} -> {sink}")
        print("MW:", mw)
        print("Value:", value)