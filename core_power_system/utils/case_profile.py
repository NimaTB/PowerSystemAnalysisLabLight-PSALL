"""
case_profile.py

Generates per-period PowerSystemCase snapshots for the
day-ahead (DA) and real-time (RT) markets.

A CaseProfile owns exactly one responsibility:

    "What does the system look like at period t?"

It does NOT solve anything and it does NOT know about SCED,
SCUC, or settlement. It only knows how to take a base case
and stamp out a sequence of modified copies, one per period,
according to a load shape.

Compatible with Python 3.8+.
"""

from copy import deepcopy
from typing import Any, Dict, Iterator, Optional, Tuple

import numpy as np


# ==========================================================
# TYPE ALIASES
# ==========================================================

BusID = Any
LoadShape = Dict[BusID, np.ndarray]


# ==========================================================
# CASE PROFILE
# ==========================================================

class CaseProfile:
    """
    Produces per-period PowerSystemCase snapshots for DA and RT
    markets, driven by a base case and a load shape.

    Parameters
    ----------
    case
        Base PowerSystemCase. Never mutated by this class —
        every returned snapshot is an independent deepcopy.

    hours
        Number of hours in the day-ahead horizon.

    rt_intervals_per_hour
        Number of real-time intervals per hour.

    da_load_shape
        Optional {bus_id -> np.array(hours,)} multipliers applied
        to each bus's base `pd`. If a bus is missing from the
        dict, it is treated as flat (multiplier = 1.0 every hour).
        If None, the whole DA horizon is flat (today's behavior).

    rt_load_shape
        Optional {bus_id -> np.array(rt_intervals,)} multipliers
        applied to each bus's base `pd`. If a bus is missing from
        the dict, it falls back to the default RT pattern. If
        None entirely, every bus uses the default RT pattern
        (reproduces the original hardcoded interval % 4 behavior).

    Notes
    -----
    Multipliers are applied to the bus's ORIGINAL `pd` value on
    the base case (captured once at construction time), not to
    whatever `pd` happens to be on a previously-built snapshot.
    This keeps periods independent of each other and independent
    of solve order.
    """

    # ------------------------------------------------------
    # DEFAULT RT PATTERN
    # ------------------------------------------------------
    #
    # Reproduces the original MarketSimulation.run_real_time()
    # behavior:
    #     interval % 4 == 0 -> 1.000
    #     interval % 4 == 1 -> 1.005
    #     interval % 4 == 2 -> 0.980
    #     interval % 4 == 3 -> 1.010
    #
    DEFAULT_RT_PATTERN = np.array([1.000, 1.005, 0.980, 1.010])

    def __init__(
        self,
        case,
        hours: int = 24,
        rt_intervals_per_hour: int = 4,
        da_load_shape: Optional[LoadShape] = None,
        rt_load_shape: Optional[LoadShape] = None,
    ):

        self.case = case

        self.hours = hours

        self.rt_intervals_per_hour = rt_intervals_per_hour

        self.rt_intervals = hours * rt_intervals_per_hour

        # --------------------------------------------------
        # BASE LOAD  (captured once, never mutated)
        # --------------------------------------------------

        self.base_pd: Dict = {
            bus_id: bus.pd
            for bus_id, bus in self.case.buses.items()
        }

        # --------------------------------------------------
        # LOAD SHAPES
        # --------------------------------------------------

        self.da_load_shape = self._build_da_shape(da_load_shape)

        self.rt_load_shape = self._build_rt_shape(rt_load_shape)

    # ======================================================
    # SHAPE CONSTRUCTION
    # ======================================================

    def _build_da_shape(
        self,
        da_load_shape: Optional[LoadShape],
    ) -> LoadShape:
        """
        Fill in a flat (all-ones) multiplier array for any bus
        not explicitly provided. Default: fully flat horizon.
        """

        shape: LoadShape = {}

        provided = da_load_shape or {}

        for bus_id in self.base_pd:

            if bus_id in provided:

                arr = np.asarray(provided[bus_id], dtype=float)

                if arr.shape != (self.hours,):
                    raise ValueError(
                        f"da_load_shape for bus {bus_id} must have "
                        f"shape ({self.hours},), got {arr.shape}"
                    )

                shape[bus_id] = arr

            else:

                shape[bus_id] = np.ones(self.hours)

        return shape

    def _build_rt_shape(
        self,
        rt_load_shape: Optional[LoadShape],
    ) -> LoadShape:
        """
        Fill in the default repeating RT pattern for any bus
        not explicitly provided.
        """

        shape: LoadShape = {}

        provided = rt_load_shape or {}

        default = np.resize(
            self.DEFAULT_RT_PATTERN,
            self.rt_intervals,
        )

        for bus_id in self.base_pd:

            if bus_id in provided:

                arr = np.asarray(provided[bus_id], dtype=float)

                if arr.shape != (self.rt_intervals,):
                    raise ValueError(
                        f"rt_load_shape for bus {bus_id} must have "
                        f"shape ({self.rt_intervals},), got {arr.shape}"
                    )

                shape[bus_id] = arr

            else:

                shape[bus_id] = default.copy()

        return shape

    # ======================================================
    # SNAPSHOT BUILDING
    # ======================================================

    def _build_snapshot(
        self,
        load_shape: LoadShape,
        period: int,
    ):
        """
        Deepcopy the base case and overwrite each bus's `pd`
        using base_pd[bus_id] * load_shape[bus_id][period].
        """

        snapshot = deepcopy(self.case)

        for bus_id, bus in snapshot.buses.items():

            base = self.base_pd[bus_id]

            multiplier = load_shape[bus_id][period]

            bus.pd = base * multiplier

        return snapshot

    # ======================================================
    # DAY-AHEAD ACCESS
    # ======================================================

    def da_case(self, hour: int):
        """
        Return a single PowerSystemCase snapshot for DA hour `hour`.
        """

        self._check_period(hour, self.hours, "hour")

        return self._build_snapshot(self.da_load_shape, hour)

    def da_cases(self) -> Iterator[Tuple[int, "PowerSystemCase"]]:
        """
        Yield (hour, case_snapshot) for every DA hour, in order.
        """

        for hour in range(self.hours):

            yield hour, self.da_case(hour)

    def da_load_matrix(self) -> Dict:
        """
        Return the full DA load matrix directly, without building
        any PowerSystemCase snapshots.

        Returns
        -------
        dict
            { bus_id -> np.array(hours,) }, where each array is
            base_pd[bus_id] * da_load_shape[bus_id] -- i.e. exactly
            the `pd` values that da_cases() would produce for that
            bus across all hours, computed directly and cheaply
            (no deepcopy).

        Notes
        -----
        Intended for solvers like SCUCSolver that need the full
        horizon's load as a single batched input, rather than one
        case snapshot per hour.
        """

        return {
            bus_id: self.base_pd[bus_id] * self.da_load_shape[bus_id]
            for bus_id in self.base_pd
        }

    # ======================================================
    # REAL-TIME ACCESS
    # ======================================================

    def rt_case(self, interval: int):
        """
        Return a single PowerSystemCase snapshot for RT interval
        `interval`.
        """

        self._check_period(interval, self.rt_intervals, "interval")

        return self._build_snapshot(self.rt_load_shape, interval)

    def rt_cases(self) -> Iterator[Tuple[int, "PowerSystemCase"]]:
        """
        Yield (interval, case_snapshot) for every RT interval,
        in order.
        """

        for interval in range(self.rt_intervals):

            yield interval, self.rt_case(interval)

    # ======================================================
    # VALIDATION
    # ======================================================

    @staticmethod
    def _check_period(period: int, n_periods: int, label: str) -> None:

        if not (0 <= period < n_periods):

            raise IndexError(
                f"{label}={period} out of range "
                f"[0, {n_periods})"
            )

    # ======================================================
    # REPRESENTATION
    # ======================================================

    def __repr__(self) -> str:

        return (
            f"CaseProfile("
            f"case={self.case.name!r}, "
            f"hours={self.hours}, "
            f"rt_intervals_per_hour={self.rt_intervals_per_hour}, "
            f"rt_intervals={self.rt_intervals})"
        )


# ==========================================================
# USAGE EXAMPLE
# ==========================================================

if __name__ == "__main__":

    import sys
    sys.path.insert(0, "/home/claude/cp_test")

    from software.core_power_system.utils.bus import Bus
    from software.core_power_system.utils.branch import Branch
    from software.core_power_system.utils.power_system_case import PowerSystemCase

    # ------------------------------------------------------
    # BUILD A TINY 3-BUS CASE
    # ------------------------------------------------------

    case = PowerSystemCase(name="3-bus-test", base_mva=100.0)

    b1 = Bus(bus_id=1, name="Slack-Bus")
    b1.bus_type = "SLACK"

    b2 = Bus(bus_id=2, name="Gen-Bus")
    b2.bus_type = "PV"
    b2.pg_max = 200.0

    b3 = Bus(bus_id=3, name="Load-Bus")
    b3.bus_type = "PQ"
    b3.pd = 100.0

    for bus in (b1, b2, b3):
        case.add_bus(bus)

    br1 = Branch(branch_id=1, from_bus=1, to_bus=2)
    br2 = Branch(branch_id=2, from_bus=2, to_bus=3)

    for branch in (br1, br2):
        case.add_edge(branch)

    print(case)
    print("base pd at bus 3:", case.buses[3].pd)

    # ------------------------------------------------------
    # DEFAULT PROFILE (flat DA, default RT pattern)
    # ------------------------------------------------------

    profile = CaseProfile(case, hours=24, rt_intervals_per_hour=4)
    print("\n", profile)

    print("\n--- DA: flat load (default) ---")
    for hour, case_t in profile.da_cases():
        if hour < 3:
            print(f"hour {hour:2d} | bus 3 pd = {case_t.buses[3].pd:.2f}")

    print("\n--- RT: default repeating pattern ---")
    for interval, case_t in profile.rt_cases():
        if interval < 8:
            print(
                f"interval {interval:2d} | "
                f"bus 3 pd = {case_t.buses[3].pd:.2f}"
            )

    # confirm base case untouched
    print("\nbase case bus 3 pd untouched:", case.buses[3].pd)

    # ------------------------------------------------------
    # CUSTOM DA SHAPE (e.g. simple daily curve)
    # ------------------------------------------------------

    da_curve = 1.0 + 0.3 * np.sin(np.linspace(0, np.pi, 24))

    profile2 = CaseProfile(
        case,
        hours=24,
        rt_intervals_per_hour=4,
        da_load_shape={3: da_curve},
    )

    print("\n--- DA: custom daily curve on bus 3 ---")
    for hour, case_t in profile2.da_cases():
        if hour % 6 == 0:
            print(f"hour {hour:2d} | bus 3 pd = {case_t.buses[3].pd:.2f}")

    # other buses with no load stay at their base pd (0.0 here)
    print("bus 1 pd (no load, unaffected):", profile2.da_case(0).buses[1].pd)

    # ------------------------------------------------------
    # SINGLE-PERIOD ACCESS
    # ------------------------------------------------------

    print("\n--- single period access ---")
    print("da_case(5).buses[3].pd  :", profile.da_case(5).buses[3].pd)
    print("rt_case(10).buses[3].pd :", profile.rt_case(10).buses[3].pd)

    # ------------------------------------------------------
    # OUT-OF-RANGE CHECK
    # ------------------------------------------------------

    try:
        profile.da_case(24)
    except IndexError as e:
        print("\nExpected IndexError:", e)