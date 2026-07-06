# market_model.py

class MarketModel:

    def __init__(self, state):
        self.state  = state
        self.case   = state.case
        self.solver = state.solver

        from core_power_system.utils.ptdf import PTDFCalculator
        self.ptdf = PTDFCalculator(self.case).build()

    def lmp(self, bus_id):
        return self.state.lmps[bus_id]

    def lmp_table(self):
        return [
            {"bus": bus.bus_id, "lmp": self.state.lmps.get(bus.bus_id, 0.0)}
            for bus in self.case.buses.values()
        ]

    def energy_price(self):
        slack = self.case.slack_bus()
        return self.state.lmps.get(slack.bus_id, 0.0)  # bus_id not node_id

    def congestion_component(self):
        lam = self.energy_price()
        return {
            bus_id: lmp - lam
            for bus_id, lmp in self.state.lmps.items()
        }

    def price_spread(self, source_bus, sink_bus):
        return self.state.lmps[sink_bus] - self.state.lmps[source_bus]

    def congestion_revenue(self):
        revenue = 0.0
        for bus in self.case.buses.values():
            lmp = self.state.lmps.get(bus.bus_id, 0.0)
            revenue += lmp * bus.pd
            revenue -= lmp * bus.pg
        return revenue

    def ftr_value(self, source_bus, sink_bus, mw):
        return self.price_spread(source_bus, sink_bus) * mw

    def transaction_impact(self, source_bus, sink_bus, mw=1.0):
        s = self.case.buses[source_bus].idx
        t = self.case.buses[sink_bus].idx
        return mw * (self.ptdf[:, s] - self.ptdf[:, t])

    def all_ftrs(self, mw=100):
        buses = list(self.case.buses.keys())
        return [
            {
                "source": s, "sink": t, "mw": mw,
                "spread": self.price_spread(s, t),
                "value":  self.ftr_value(s, t, mw),
            }
            for s in buses for t in buses if s != t
        ]

    def best_longs(self, mw=100, top_n=10):
        return sorted(self.all_ftrs(mw), key=lambda x: x["value"], reverse=True)[:top_n]

    def best_shorts(self, mw=100, top_n=10):
        return sorted(self.all_ftrs(mw), key=lambda x: x["value"])[:top_n]

    def highest_lmp_buses(self, n=5):
        return sorted(
            [(bid, self.state.lmps.get(bid, 0.0)) for bid in self.case.buses],
            key=lambda x: x[1], reverse=True
        )[:n]

    def lowest_lmp_buses(self, n=5):
        return sorted(
            [(bid, self.state.lmps.get(bid, 0.0)) for bid in self.case.buses],
            key=lambda x: x[1]
        )[:n]

    def summary(self):
        print("\n" + "=" * 60)
        print("MARKET MODEL")
        print("=" * 60)
        print(f"\nEnergy Price      : {self.energy_price():.4f}")
        print(f"Congestion Revenue: {self.congestion_revenue():.4f}")
        print("\nLMP TABLE:")
        for row in self.lmp_table():
            print(f"  Bus {row['bus']:2d} | LMP = {row['lmp']:10.4f}")
        print("\nTop LMP buses:")
        for bus_id, lmp in self.highest_lmp_buses():
            print(f"  Bus {bus_id}: {lmp:.4f}")
        print("=" * 60)