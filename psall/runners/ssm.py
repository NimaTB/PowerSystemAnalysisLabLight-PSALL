"""psall/runners/ssm.py — Small Signal Stability Analysis runner."""

from __future__ import annotations
from typing import Optional
from psall.runners.base import BaseRunner
from psall.logging.logger import PSALLLogger


class SSMRunner(BaseRunner):

    def __init__(self, case_path: str, logger: Optional[PSALLLogger] = None):
        super().__init__(case_path, logger=logger)

    def run(
        self,
        run_time_domain: bool = True,
        disturbance_pu: float = 0.05,
        t_end: float = 20.0,
        n_steps: int = 500,
        show_plot: bool = False,
        interactive: bool = False,
        save_plots: bool = False,
        block_on_interactive: bool = True,
    ) -> dict:
        """
        Run small signal stability analysis.

        Plotting uses the NONLINEAR swing-equation simulation only
        (machine.simulate()) — matching the reference workflow's
        Scenario A. No separate linearized simulation is run.

        Parameters
        ----------
        run_time_domain : bool
            Run the nonlinear time-domain step-disturbance simulation.
            Required for the Angles / Frequencies / All States plot tabs.
        disturbance_pu : float
            Step size applied to Gen 1's mechanical power, in pu.
            Added before simulate(), then removed after — matches
            machine.pm0[0] += DISTURBANCE ... machine.pm0[0] -= DISTURBANCE
            in the reference script exactly.
        t_end, n_steps : float, int
            Simulation horizon and resolution.
        show_plot : bool
            Master switch — if False, no plot is produced at all.
        interactive : bool
            If True (and show_plot), open the D3 browser viewer via
            DynamicPlot.show_interactive() instead of static matplotlib
            figures.
        save_plots : bool
            Static mode only — save each matplotlib figure to gplots/.
        block_on_interactive : bool
            If True, keep the process alive after opening the browser
            view until Ctrl-C.
        """
        import numpy as np
        from core_power_system.solvers.dcpf_solver import DCPFSolver
        from core_power_system.dynamic.classical_machine_model import (
            ClassicalMachineModel,
        )
        from core_power_system.dynamic.small_signal_model import SmallSignalModel

        log = self.log
        log.section("SMALL SIGNAL STABILITY ANALYSIS", module="ssm")

        # ── step 1: power flow ────────────────────────────────────────
        log.info("  Running DC power flow for operating point…", module="ssm")

        DEFAULT_XPD = 0.15
        n_patched = 0
        for bus in self.case.generator_buses():
            if abs(getattr(bus, "xpd", 0.0)) < 1e-8:
                bus.xpd = DEFAULT_XPD
                n_patched += 1
        if n_patched:
            log.warn(
                f"Assigned default xpd={DEFAULT_XPD} pu to {n_patched} "
                "generator(s) — set bus.xpd in the case file for accuracy."
            )

        dcpf = DCPFSolver(self.case)
        dcpf.solve()

        # ── step 2: machine model ─────────────────────────────────────
        machine = ClassicalMachineModel(self.case)
        machine.initialize_from_pf()

        log.sub("Generator operating point", module="ssm")
        log.info(
            f"  {'Gen':>4}  {'Bus':<10}  {'Ep (pu)':>8}  "
            f"{'δ₀ (deg)':>10}  {'Pm (pu)':>8}  {'Xdp (pu)':>9}",
            module="ssm",
        )
        log.rule(module="ssm")
        for k, bus in enumerate(machine.generators):
            log.info(
                f"  {k+1:>4}  {bus.name:<10}  {machine.E[k]:>8.4f}  "
                f"{np.degrees(machine.delta0[k]):>10.3f}  "
                f"{machine.pm0[k]:>8.4f}  {machine.xpd[k]:>9.4f}",
                module="ssm",
            )

        # ── step 3: small signal model ────────────────────────────────
        ssm = SmallSignalModel(machine)
        ssm.build_state_matrix()
        ssm.eigen_analysis()
        zeta      = ssm.damping_ratios()
        stability = ssm.stability_analysis()

        log.sub("Modal summary", module="ssm")
        log.info(
            f"  {'Mode':>4}  {'Eigenvalue':>26}  {'f (Hz)':>7}  {'ζ':>7}  {'Status'}",
            module="ssm",
        )
        log.rule(module="ssm")

        zero_tol = 1e-4
        for k, lam in enumerate(ssm.eigvals):
            freq = abs(np.imag(lam)) / (2 * np.pi)
            z    = zeta[k]
            mag  = abs(lam)
            if mag < zero_tol:
                status, z_str = "COI (reference)", "   —"
            elif np.isnan(z):
                status, z_str = "real mode",       "   —"
            elif z < 0:
                status, z_str = "*** UNSTABLE ***", f"{z:7.4f}"
            elif z < 0.03:
                status, z_str = "! poorly damped",  f"{z:7.4f}"
            elif z < 0.05:
                status, z_str = "low damping",      f"{z:7.4f}"
            else:
                status, z_str = "OK",               f"{z:7.4f}"
            log.info(
                f"  {k+1:>4}  {lam.real:+10.4f}{lam.imag:+10.4f}j  "
                f"{freq:7.3f}  {z_str}  {status}",
                module="ssm",
            )

        log.info(f"\n  System stable   : {stability['stable']}",        module="ssm")
        log.info(f"  Max real part   : {stability['max_real_part']:.6f}", module="ssm")

        if log.is_verbose:
            ssm.critical_mode_report()
            ssm.inter_area_report()

        # ── step 4: NONLINEAR time-domain simulation only ──────────────
        # Matches ssm_runner_ieee20.py Scenario A exactly:
        #   machine.pm0[0] += DISTURBANCE
        #   sol_nl = machine.simulate(t_span=t_span, t_eval=t_eval)
        #   machine.pm0[0] -= DISTURBANCE
        # No linearized simulation is run — dropped NetworkDynamics.simulate_linear().
        sol = None
        dyn = None

        if run_time_domain or interactive:
            if interactive and not run_time_domain:
                log.warn(
                    "interactive plot requested with run_time_domain=False — "
                    "running the nonlinear simulation anyway so the "
                    "Angles/Frequencies/States tabs have data."
                )

            log.sub(
                f"Time-domain — {disturbance_pu} pu step on Gen 1",
                module="ssm",
            )
            t_eval = np.linspace(0.0, t_end, n_steps)
            machine.pm0[0] += disturbance_pu
            sol = machine.simulate(t_span=(0.0, t_end), t_eval=t_eval)
            machine.pm0[0] -= disturbance_pu
            log.info(f"  Status : {sol.message}", module="ssm")
            log.info(f"  Steps  : {len(sol.t)}",  module="ssm")

            if show_plot:
                # DynamicPlot needs an object exposing .t_history, .x_history,
                # .A, and .is_classical — ClassicalMachineModel already has
                # the first three of those four directly (it has .A? no —
                # only SmallSignalModel does). So we attach ssm.A onto the
                # machine itself rather than introducing a second simulated
                # object. This is purely a thin adapter, not a re-simulation.
                machine.A = ssm.A
                machine.is_classical = True
                dyn = machine   # DynamicPlot reads t_history/x_history/A from here

        # ── step 5: plotting ─────────────────────────────────────────
        if show_plot:
            from core_plot.dynamic_plot import DynamicPlot

            if dyn is None:
                log.warn(
                    "Cannot plot — no time-domain simulation was run. "
                    "Set run_time_domain=True (omit --no-time-domain)."
                )
            else:
                dplot = DynamicPlot(self.case, dyn, ssm=ssm)

                if interactive:
                    log.info("  Opening interactive dynamic plot…", module="plot")
                    dplot.show_interactive(block=block_on_interactive)
                else:
                    log.info("  Generating static plots…", module="plot")
                    dplot.plot_states(save=save_plots, filename="ssm_states.pdf")
                    dplot.plot_angles(save=save_plots, filename="ssm_angles.pdf")
                    dplot.plot_frequencies(save=save_plots, filename="ssm_frequencies.pdf")
                    dplot.plot_eigenvalues(save=save_plots, filename="ssm_eigenvalues.pdf")
                    dplot.plot_modes(num_modes=min(4, machine.ng), save=save_plots,
                                     filename="ssm_modes.pdf")
                    dplot.plot_voltage_profile(save=save_plots,
                                               filename="ssm_voltage_profile.pdf")

        return {
            "solver" : "ssm",
            "stable" : stability["stable"],
            "eigvals": ssm.eigvals,
            "machine": machine,
            "ssm"    : ssm,
            "sol"    : sol,
            "case"   : self.case,
        }