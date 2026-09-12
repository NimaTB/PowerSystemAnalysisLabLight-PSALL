from typing import Any, Callable, Dict, Optional, Sequence
import numpy as np


# ==========================================================
# TYPE ALIASES
# ==========================================================

BusID = Any
AreaID = Any
VectorLike = Sequence[float]


class Generator:

    def __init__(
        self,
        gen_id,
        bus_id,
        name=None,
    ):
        self.gen_id = gen_id
        self.bus_id = bus_id

        self.name = name or str(gen_id)

        # ==========================================
        # STATUS
        # ==========================================

        self.status = 1

        # ==========================================
        # ACTIVE POWER
        # ==========================================

        self.pg = 0.0
        self.pg_min = 0.0
        self.pg_max = 0.0

        # ==========================================
        # REACTIVE POWER
        # ==========================================

        self.qg = 0.0
        self.qg_min = -999.0
        self.qg_max = 999.0

        # ==========================================
        # VOLTAGE CONTROL
        # ==========================================

        self.vm_setpoint = 1.0

        # ==========================================
        # COST
        # ==========================================

        self.cost_c0 = 0.0
        self.cost_c1 = 0.0
        self.cost_c2 = 0.0

        self.startup_cost = 0.0
        self.shutdown_cost = 0.0

        # ==========================================
        # DYNAMICS
        # ==========================================

        self.xpd = 0.0