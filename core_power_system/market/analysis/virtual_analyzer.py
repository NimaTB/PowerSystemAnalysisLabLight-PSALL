"""
virtual_trader_m.py

INC / DEC trader

INC:
    Sell DA
    Buy RT

DEC:
    Buy DA
    Sell RT
"""

from core_power_system.market.participants.market_participant import (
    MarketParticipant,
)


class VirtualTrader(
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

        self.virtual_pnl = 0.0

    # =====================================================
    # INC
    # =====================================================

    def add_inc(
        self,
        bus,
        mw,
        da_price,
        rt_price,
    ):

        self.add_virtual_position(

            {
                "type": "INC",
                "bus": bus,
                "mw": mw,
                "da": da_price,
                "rt": rt_price,
            }

        )

    # =====================================================
    # DEC
    # =====================================================

    def add_dec(
        self,
        bus,
        mw,
        da_price,
        rt_price,
    ):

        self.add_virtual_position(

            {
                "type": "DEC",
                "bus": bus,
                "mw": mw,
                "da": da_price,
                "rt": rt_price,
            }

        )

    # =====================================================
    # PROFIT
    # =====================================================

    def profit(self):

        total = 0.0

        for p in self.virtual_positions:

            mw = p["mw"]

            da = p["da"]

            rt = p["rt"]

            if p["type"] == "INC":

                pnl = mw * (
                    da - rt
                )

            else:

                pnl = mw * (
                    rt - da
                )

            total += pnl

        return total

    # =====================================================
    # SETTLEMENT
    # =====================================================

    def settle_virtuals(self):

        pnl = self.profit()

        self.virtual_pnl += pnl

        self.settle(
            pnl,
            "Virtual Settlement",
        )

        return pnl

    # =====================================================
    # REPORT
    # =====================================================

    def summary(self):

        super().summary()

        print(
            "Virtual PnL :",
            round(
                self.virtual_pnl,
                2,
            ),
        )

        print()

        for p in self.virtual_positions:

            mw = p["mw"]

            da = p["da"]

            rt = p["rt"]

            if p["type"] == "INC":

                pnl = mw * (
                    da - rt
                )

            else:

                pnl = mw * (
                    rt - da
                )

            print(
                f"{p['type']} | "
                f"Bus {p['bus']} | "
                f"{mw} MW | "
                f"PnL={pnl:.2f}"
            )

        print()

        print(
            "Portfolio PnL:",
            self.profit(),
        )