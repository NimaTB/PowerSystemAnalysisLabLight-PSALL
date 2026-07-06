from typing import Any, Callable, Dict, Optional, Sequence
import numpy as np


# ==========================================================
# TYPE ALIASES
# ==========================================================

BranchID = Any
BusID = Any
VectorLike = Sequence[float]


# ==========================================================
# BRANCH
# ==========================================================

class Branch:

    def __init__(
        self,
        branch_id: BranchID,
        from_bus: BusID,
        to_bus: BusID,
        idx: Optional[int] = None,
        name: Optional[str] = None,
    ):

        self.branch_id: BranchID = branch_id

        self.from_bus: BusID = from_bus

        self.to_bus: BusID = to_bus

        self.idx: Optional[int] = idx

        self.name: str = (
            name
            if name is not None
            else str(branch_id)
        )

        self.r = 0.0
        self.x = 0.01

        self.weight = 1.0

        self.b = 0.0

        self.tap = 1.0
        self.shift = 0.0

        self.rateA = 9999.0

        self.flow_max = 9999.0
        self.flow_min = -9999.0

        self.p_from = 0.0
        self.q_from = 0.0

        self.p_to = 0.0
        self.q_to = 0.0

        self.p_flow = 0.0
        self.q_flow = 0.0
        self.flow = 0.0 # active power flow


    # ======================================================
    # REPRESENTATION
    # ======================================================

    def __repr__(self) -> str:

        return (
            f"Branch("
            f"branch_id={self.branch_id}, "
            f"idx={self.idx}, "
            f"from_bus={self.from_bus}, "
            f"to_bus={self.to_bus}, "
        )

