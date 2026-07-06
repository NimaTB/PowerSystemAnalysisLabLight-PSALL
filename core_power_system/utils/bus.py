from typing import Any, Callable, Dict, Optional, Sequence
import numpy as np


# ==========================================================
# TYPE ALIASES
# ==========================================================

BusID = Any
AreaID = Any
VectorLike = Sequence[float]


# ==========================================================
# BUS
# ==========================================================

class Bus:

    def __init__(
        self,
        bus_id: BusID,
        idx: Optional[int] = None,
        name: Optional[str] = None,
        area: Optional[AreaID] = None,
        embed: Optional[VectorLike] = None,
    ):

        # ==================================================
        # TOPOLOGY
        # ==================================================
        self.bus_id = bus_id

        self.idx = idx

        self.name = (
            name
            if name is not None
            else str(bus_id)
        )

        self.area = area

        self.embed = (
            np.asarray(embed, dtype=float)
            if embed is not None
            else np.array([], dtype=float)
        )

        # ==================================================
        # BUS TYPE
        # ==================================================

        self.bus_type = "PQ"

        # ==================================================
        # VOLTAGE
        # ==================================================

        self.vm = 1.0
        self.va = 0.0

        self.vmin = 0.90
        self.vmax = 1.10

        # ==================================================
        # COST COEFFICIENTS ACTIVE POWER
        # ==================================================

        self.cost_c0 = 0.0
        self.cost_c1 = 0.0
        self.cost_c2 = 0.0

        # ==================================================
        # ACTIVE POWER
        # ==================================================

        self.pg = 0.0
        self.pd = 0.0

        self.pg_min = 0.0
        self.pg_max = 0.0

        # ==================================================
        # REACTIVE POWER
        # ==================================================

        self.qg = 0.0
        self.qd = 0.0

        self.qg_min = -999.0
        self.qg_max = 999.0

        # ==================================================
        # SHUNT
        # ==================================================

        self.gs = 0.0
        self.bs = 0.0

        # ==================================================
        # SPECIFIED INJECTIONS
        # ==================================================

        self.p = 0.0
        self.q = 0.0

        # ==================================================
        # CALCULATED INJECTIONS
        # ==================================================

        self.p_calc = 0.0
        self.q_calc = 0.0

        # ==================================================
        # POWER MISMATCH
        # ==================================================

        self.dp = 0.0
        self.dq = 0.0

        # ==================================================
        # GENERATOR DYNAMICS
        # ==================================================

        self.xpd = 0.0

        # ==================================================
        # GENERATOR ECONOMICS
        # ==================================================

        self.startup_cost = 0.0
        self.shutdown_cost = 0.0

    # ======================================================
    # RESOURCE FUNCTIONS
    # ======================================================

    @property
    def p_inj(self):
        return self.pg - self.pd

    @property
    def q_inj(self):
        return self.qg - self.qd

    # ======================================================
    # SETTERS
    # ======================================================

    def set_embedding(
        self,
        embed: VectorLike,
    ) -> None:

        self.embed = np.asarray(embed, dtype=float)

    # ======================================================
    # REPRESENTATION
    # ======================================================

    def __repr__(self) -> str:

        return (
            f"Bus("
            f"bus_id={self.bus_id}, "
            f"idx={self.idx}, "
            f"name='{self.name}')"
        )

