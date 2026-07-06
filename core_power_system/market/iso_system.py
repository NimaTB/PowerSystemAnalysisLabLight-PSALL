# iso_system.py

from core_power_system.solvers.solver_state import SolverState


class ISOSystem:

    def __init__(self, case, solver_cls):

        self.case   = case
        self.solver_cls = solver_cls
        # solver is NOT constructed eagerly: solver_cls may require
        # arguments (e.g. SCEDEconSolver needs generator_offers /
        # demand_bids) that don't exist yet at ISOSystem construction
        # time. solve() builds the solver instance itself, given
        # whatever arguments it's called with.
        self.solver = None
        self.state  = None

    # =====================================================
    # SCUC  (Day-Ahead Unit Commitment)
    # =====================================================

    def solve_scuc(self, profile, lmps=None):
        """
        Run SCUC over the full DA horizon defined by `profile`,
        using profile.da_load_matrix() so each hour's commitment
        decision sees the correct hourly load (instead of a flat
        broadcast of a single total_load value).

        Parameters
        ----------
        profile : CaseProfile
            Supplies the horizon length (profile.hours) and the
            per-hour load matrix via profile.da_load_matrix().
        lmps : dict, optional
            { bus_id -> float } DA LMPs to use for revenue
            calculation. If None, revenue is computed at zero price
            (uplift will equal cost).

        Returns
        -------
        SCUCState
        """

        from core_power_system.solvers.scuc_solver import SCUCSolver
        from core_power_system.solvers.scuc_state import SCUCState

        solver = SCUCSolver(
            self.case,
            horizon=profile.hours,
            load_matrix=profile.da_load_matrix(),
        )

        # Inject DA prices before solving so _compute_economics
        # can calculate revenue in the same pass.
        if lmps is not None:
            solver.lmps = lmps

        solver.solve()
        state = SCUCState(solver)
        # state.summary()

        return state

    # =====================================================
    # RT-SCED  (Real-Time Economic Dispatch, single shot)
    # =====================================================

    def solve_sced(self, generator_offers, demand_bids):
        """
        Run RT-SCED once on self.case and return a frozen SolverState.

        Parameters
        ----------
        generator_offers : dict
            { bus_id -> [(mw, price), ...] }, e.g. from
            participant_offers.collect_generator_offers(...).
        demand_bids : dict
            { bus_id -> [(mw, price), ...] }, e.g. from
            participant_offers.collect_demand_bids(...).
        """

        from core_power_system.solvers.sced_econ_solver import SCEDEconSolver

        solver = SCEDEconSolver(
            self.case,
            generator_offers=generator_offers,
            demand_bids=demand_bids,
        )
        solver.solve()
        solver_state = SolverState(
            self.case,
            solver,
            status="OK",
            generator_offers=generator_offers,
            demand_bids=demand_bids,
        )
        solver_state.summary()

        return solver_state

    # =====================================================
    # DAY-AHEAD MARKET  (one SCED per hour, driven by a CaseProfile)
    # =====================================================

    def run_day_ahead(self, profile, generator_offers, demand_bids, safe_mode=True):
        """
        Solve one SCED per DA hour.

        Parameters
        ----------
        profile : CaseProfile
            Supplies the per-hour PowerSystemCase snapshots via
            profile.da_cases().
        generator_offers : dict
            { bus_id -> [(mw, price), ...] }, used for EVERY DA
            hour (offers are assumed constant across the horizon
            in this version -- see note in _run_periods).
        demand_bids : dict
            { bus_id -> [(mw, price), ...] }, same constant-across-
            horizon assumption as generator_offers.
        safe_mode : bool
            If True, a failed hour does not abort the run — it is
            recorded as a FAILED SolverState (flat fallback) and
            the loop continues to the next hour.

        Returns
        -------
        dict[int, SolverState]
            { hour -> SolverState }, one entry per DA hour.
        """

        return self._run_periods(
            profile.da_cases(),
            generator_offers,
            demand_bids,
            safe_mode=safe_mode,
        )

    # =====================================================
    # REAL-TIME MARKET  (one SCED per RT interval, driven by a CaseProfile)
    # =====================================================

    def run_real_time(self, profile, generator_offers, demand_bids, safe_mode=True):
        """
        Solve one SCED per RT interval.

        Parameters
        ----------
        profile : CaseProfile
            Supplies the per-interval PowerSystemCase snapshots via
            profile.rt_cases().
        generator_offers : dict
            { bus_id -> [(mw, price), ...] }, used for EVERY RT
            interval (see note in _run_periods).
        demand_bids : dict
            { bus_id -> [(mw, price), ...] }, same.
        safe_mode : bool
            Same behavior as run_day_ahead — failures are isolated
            per interval.

        Returns
        -------
        dict[int, SolverState]
            { interval -> SolverState }, one entry per RT interval.
        """

        return self._run_periods(
            profile.rt_cases(),
            generator_offers,
            demand_bids,
            safe_mode=safe_mode,
        )

    # =====================================================
    # SHARED PER-PERIOD SOLVE LOOP
    # =====================================================

    def _run_periods(self, period_cases, generator_offers, demand_bids, safe_mode=True):
        """
        Run SCEDEconSolver on each (period, case) pair from
        period_cases, returning {period -> SolverState}.

        A failure in one period is isolated from the others when
        safe_mode=True — matching the existing solve() contract.

        Note
        ----
        The SAME generator_offers / demand_bids dicts are reused
        for every period in period_cases -- offer/bid blocks do not
        currently vary hour-to-hour or interval-to-interval. If you
        need time-varying offers/bids (e.g. a generator that only
        offers certain hours, or different RT vs DA pricing), that
        would need to be threaded in as a per-period lookup instead
        of a single fixed dict -- flagging this as a known
        simplification, not yet supported.
        """

        from core_power_system.solvers.sced_econ_solver import SCEDEconSolver

        results = {}

        for period, case_t in period_cases:
            print("-" * 80)
            print(f"RUNNING SCED at period {period} ")
            print("-" * 80)
            try:
                solver = SCEDEconSolver(
                    case_t,
                    generator_offers=generator_offers,
                    demand_bids=demand_bids,
                )
                solver.solve()

                results[period] = SolverState(
                    case_t,
                    solver,
                    status="OK",
                    generator_offers=generator_offers,
                    demand_bids=demand_bids,
                )
                results[period].summary()

            except Exception as e:

                if not safe_mode:
                    raise

                print(
                    f"WARNING: SCED failed at period {period} "
                    f"({e}), using fallback flat state"
                )

                results[period] = self._build_fallback_state(case_t)

        return results

    # =====================================================
    # GENERIC SOLVE  (DCOPF / SCED via injected solver_cls)
    # =====================================================

    def solve(self, generator_offers, demand_bids, safe_mode=True):
        """
        Run self.solver_cls(self.case, generator_offers, demand_bids)
        and freeze the result into a SolverState.

        safe_mode=True — never crash the simulation; returns a
        fallback flat state on failure.

        Parameters
        ----------
        generator_offers : dict
            { bus_id -> [(mw, price), ...] }
        demand_bids : dict
            { bus_id -> [(mw, price), ...] }
        """

        try:
            self.solver = self.solver_cls(
                self.case,
                generator_offers=generator_offers,
                demand_bids=demand_bids,
            )
            self.solver.solve()

            self.state = SolverState(
                self.case,
                self.solver,
                status="OK",
                generator_offers=generator_offers,
                demand_bids=demand_bids,
            )

            return self.state

        except Exception as e:

            if not safe_mode:
                raise

            print(f"WARNING: solver failed ({e}), using fallback flat state")

            self.state = self._build_fallback_state(self.case)

            return self.state

    def get_state(self):

        if self.state is None:
            raise RuntimeError("ISO not solved yet — call solve() first.")

        return self.state

    # =====================================================
    # FALLBACK STATE
    # =====================================================

    def _build_fallback_state(self, case):
        """
        Build a flat (all-zero) SolverState for the given case.
        Used whenever a solve fails and safe_mode=True.
        """

        class _FlatSolver:
            def __init__(self, case):
                self.lmps  = {bus.bus_id: 0.0 for bus in case.buses.values()}
                self.flows = {br.branch_id: 0.0 for br in case.branches.values()}
                self.pg    = {bus.bus_id: 0.0 for bus in case.buses.values()}
                self.va    = {bus.bus_id: 0.0 for bus in case.buses.values()}

        return SolverState(
            case,
            _FlatSolver(case),
            status="FAILED",
        )