"""
market_participant_m.py

Base class for all market_old entities.

Examples:
    GeneratorCompany
    LoadServingEntity
    VirtualTrader
    CongestionTrader
    FTRTrader
"""


class MarketParticipant:

    def __init__(
        self,
        participant_id,
        name,
    ):

        self.participant_id = participant_id

        self.name = name

        #
        # financial state
        #

        self.cash = 0.0

        self.realized_pnl = 0.0

        self.unrealized_pnl = 0.0

        #
        # positions
        #

        self.positions = []

        self.ftr_positions = []

        self.virtual_positions = []

        #
        # transaction history
        #

        self.ledger = []

    # ==================================================
    # CASH MOVEMENT
    # ==================================================

    def settle(
        self,
        amount,
        description="",
    ):

        self.cash += amount

        self.realized_pnl += amount

        self.ledger.append(
            {
                "amount": amount,
                "description": description,
            }
        )

    # ==================================================
    # POSITION MANAGEMENT
    # ==================================================

    def add_position(
        self,
        position,
    ):

        self.positions.append(position)

    def add_ftr(
        self,
        ftr,
    ):

        self.ftr_positions.append(ftr)

    def add_virtual_position(
        self,
        position,
    ):

        self.virtual_positions.append(position)

    # ==================================================
    # REPORTING
    # ==================================================

    def summary(self):

        print()
        print("=" * 60)

        print(self.name)

        print("=" * 60)

        print(
            "Participant ID :",
            self.participant_id,
        )

        print(
            "Cash           :",
            round(self.cash, 2),
        )

        print(
            "Realized PnL   :",
            round(self.realized_pnl, 2),
        )

        print(
            "Positions      :",
            len(self.positions),
        )

        print(
            "FTRs           :",
            len(self.ftr_positions),
        )

        print(
            "Virtuals       :",
            len(self.virtual_positions),
        )