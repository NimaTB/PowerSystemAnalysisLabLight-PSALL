"""
classical_machine_model.py

Classical (2nd-order) machine model for transient stability.

State vector (interleaved):

    x = [δ₁, ω₁, δ₂, ω₂, ..., δₙ, ωₙ]

Swing equation per machine i:

    δ̇ᵢ = ωᵢ

    Mᵢ ω̇ᵢ = Pmᵢ − Peᵢ(δ) − Dᵢ ωᵢ

Electrical power (network reduced):

    Peᵢ = Σⱼ EᵢEⱼBᵢⱼ sin(δᵢ − δⱼ)

References
----------
Kundur — Power System Stability and Control
Anderson & Fouad — Power System Control and Stability
"""

import numpy as np
from scipy.integrate import solve_ivp


class ClassicalMachineModel:

    def __init__(self, case):

        self.case = case

        # Preserve insertion order from generator_buses()
        self.generators = list(case.generator_buses())
        self.ng = len(self.generators)

        # --------------------------------------------------
        # Machine parameters (per-unit on system base)
        # Default values — overridden by initialize_from_pf
        # --------------------------------------------------

        self.M   = np.ones(self.ng)       # inertia constant H [s] (2H/ωs in swing eq.)
        self.D   = 0.1 * np.ones(self.ng) # damping coefficient [pu]
        self.E   = np.ones(self.ng)       # internal voltage magnitude E' [pu]
        self.xpd = 0.2 * np.ones(self.ng) # transient reactance [pu]

        # --------------------------------------------------
        # Operating point (set by initialize_from_pf)
        # --------------------------------------------------

        self.delta0 = np.zeros(self.ng)   # rotor angles [rad]
        self.pm0    = np.zeros(self.ng)   # mechanical power [pu]

        # --------------------------------------------------
        # Simulation results
        # --------------------------------------------------

        self.t_history = None
        self.x_history = None

    # ======================================================
    # INITIALIZE FROM POWER FLOW
    # ======================================================

    def initialize_from_pf(self):
        """
        Compute E', δ₀, Pm from the post-power-flow bus data.

        For each generator bus:
            V  = Vm ∠ Va
            S  = (Pg + jQg) / base_mva
            I  = conj(S / V)
            E' = V + j Xd' I     (internal voltage behind Xd')
            δ₀ = angle(E')
            Pm = Pg / base_mva   (mechanical power = electrical at steady state)
        """
        for k, bus in enumerate(self.generators):

            xpd = getattr(bus, "xpd", 0.2)

            if abs(xpd) < 1e-8:
                raise ValueError(
                    f"Generator at bus {bus.bus_id} has invalid xpd={xpd}"
                )

            self.xpd[k] = xpd

            V = bus.vm * np.exp(1j * np.radians(bus.va))
            S = (bus.pg + 1j * bus.qg) / self.case.base_mva
            I = np.conj(S / V)

            E_internal = V + 1j * xpd * I

            self.E[k]      = np.abs(E_internal)
            self.delta0[k] = np.angle(E_internal)
            self.pm0[k]    = bus.pg / self.case.base_mva

    # ======================================================
    # NETWORK COUPLING MATRIX
    # ======================================================

    def build_coupling_matrix(self):
        """
        Return the imaginary part of the Kron-reduced admittance matrix
        (generator internal buses only).

        B[i,j] is the transfer susceptance between generators i and j.
        For the classical model:

            Pe_i = Σⱼ Eᵢ Eⱼ Bᵢⱼ sin(δᵢ − δⱼ)

        build_reduced_ybus() performs:
            1.  Full Ybus construction
            2.  Generator bus augmentation (add Xd' shunts)
            3.  Kron reduction to generator internal nodes

        FIX: previously this method was called once per time step inside
        electrical_power() and build_state_matrix(), rebuilding the full
        Kron reduction each call.  Cache the result at initialization.
        """
        if not hasattr(self, "_Bcache"):
            Yred = self.case.build_reduced_ybus()
            # Sign convention: Pe_i = Σⱼ Eᵢ Eⱼ Bᵢⱼ sin(δᵢ − δⱼ)
            # The off-diagonal B_ij should be POSITIVE for the swing
            # equation to be written in the standard form.
            # imag(Y_ij) for a lossless branch y=1/jx gives B_ij = 1/x > 0.
            self._Bcache = np.imag(Yred)
        return self._Bcache

    def invalidate_network_cache(self):
        """Call after any topology or impedance change."""
        if hasattr(self, "_Bcache"):
            del self._Bcache

    # ======================================================
    # ELECTRICAL POWER OUTPUT
    # ======================================================

    def electrical_power(self, delta):
        """
        Compute electrical power output Pe[i] for all generators.

            Pe_i = Eᵢ² Bᵢᵢ + Σⱼ≠ᵢ Eᵢ Eⱼ Bᵢⱼ sin(δᵢ − δⱼ)

        Note: the self-term Eᵢ² Bᵢᵢ sin(0) = 0 so the loop below
        is correct, but we include Bᵢᵢ explicitly for completeness.
        For a lossless network (G=0) only the off-diagonal B_ij terms
        with i≠j contribute to Pe.
        """
        B  = self.build_coupling_matrix()
        pe = np.zeros(self.ng)

        for i in range(self.ng):
            for j in range(self.ng):
                if i == j:
                    continue
                pe[i] += (
                    self.E[i] * self.E[j]
                    * B[i, j]
                    * np.sin(delta[i] - delta[j])
                )

        return pe

    # ======================================================
    # SWING EQUATIONS (nonlinear, for time-domain simulation)
    # ======================================================

    def dynamics(self, t, x):
        """
        Right-hand side of the nonlinear swing equations.

            ẋ[2i]   = ω[i]
            ẋ[2i+1] = (Pm[i] − Pe[i] − D[i] ω[i]) / M[i]
        """
        delta = x[0::2]
        omega = x[1::2]
        pe    = self.electrical_power(delta)

        xdot = np.zeros_like(x)
        for i in range(self.ng):
            xdot[2 * i]     = omega[i]
            xdot[2 * i + 1] = (
                self.pm0[i] - pe[i] - self.D[i] * omega[i]
            ) / self.M[i]

        return xdot

    # ======================================================
    # INITIAL STATE VECTOR
    # ======================================================

    def initial_state(self):
        """
        Pack the equilibrium state into the interleaved layout.

            x0 = [δ₁⁰, 0, δ₂⁰, 0, ..., δₙ⁰, 0]
        """
        x0 = np.zeros(2 * self.ng)
        for i in range(self.ng):
            x0[2 * i]     = self.delta0[i]
            x0[2 * i + 1] = 0.0
        return x0

    # ======================================================
    # SIMULATION
    # ======================================================

    def simulate(self, t_span, t_eval, x0=None, method="RK45", rtol=1e-6, atol=1e-8):
        """
        Integrate the nonlinear swing equations.

        Parameters
        ----------
        t_span : (t0, tf)
        t_eval : array of output times
        x0     : initial state (default: equilibrium)
        method : ODE solver ('RK45', 'DOP853', 'Radau' for stiff systems)
        rtol, atol : solver tolerances

        Returns
        -------
        sol : OdeResult from scipy.integrate.solve_ivp
        """
        if x0 is None:
            x0 = self.initial_state()

        sol = solve_ivp(
            self.dynamics,
            t_span,
            x0,
            t_eval=t_eval,
            method=method,
            rtol=rtol,
            atol=atol,
            dense_output=False,
        )

        self.t_history = sol.t
        self.x_history = sol.y.T

        return sol

    # ======================================================
    # RESULT EXTRACTION HELPERS
    # ======================================================

    def rotor_angles(self):
        """Extract δ[i](t) from simulation history [rad]."""
        if self.x_history is None:
            raise RuntimeError("Run simulate() first.")
        return self.x_history[:, 0::2]   # shape (n_steps, ng)

    def rotor_speeds(self):
        """Extract ω[i](t) from simulation history [rad/s, deviation)."""
        if self.x_history is None:
            raise RuntimeError("Run simulate() first.")
        return self.x_history[:, 1::2]

    def coi_reference_angles(self):
        """
        Rotor angles referenced to the Centre of Inertia (COI).

        COI angle:  δ_COI = (Σᵢ Mᵢ δᵢ) / (Σᵢ Mᵢ)

        Eliminates the rigid-body mode from the response plots and
        gives the physical inter-machine oscillations.
        """
        delta = self.rotor_angles()                 # (n_steps, ng)
        M_total = self.M.sum()
        delta_coi = (delta @ self.M) / M_total      # (n_steps,)
        return delta - delta_coi[:, np.newaxis]      # (n_steps, ng)

    def kinetic_energy(self):
        """
        Total kinetic energy W_k(t) = ½ Σᵢ Mᵢ ωᵢ².

        Useful for energy-based stability assessment.
        """
        omega = self.rotor_speeds()
        return 0.5 * (omega ** 2 @ self.M)

    def angle_separation(self, gen_a=0, gen_b=1):
        """
        Relative rotor angle between two generators [deg].

        A growing separation (no bounded oscillation) indicates
        loss of synchronism.
        """
        delta = np.degrees(self.rotor_angles())
        return delta[:, gen_a] - delta[:, gen_b]

    # ======================================================
    # PRINT SUMMARY
    # ======================================================

    def print_operating_point(self):
        """Print post-initialization operating point."""
        print()
        print("=" * 55)
        print("GENERATOR OPERATING POINT")
        print("=" * 55)
        print(f"{'Gen':>4}  {'Bus':>5}  {'Ep (pu)':>8}  "
              f"{'δ₀ (deg)':>9}  {'Pm (pu)':>8}  {'Xdp (pu)':>9}")
        print("-" * 55)
        for k, bus in enumerate(self.generators):
            print(
                f"{k+1:>4}  {bus.bus_id:>5}  "
                f"{self.E[k]:>8.4f}  "
                f"{np.degrees(self.delta0[k]):>9.3f}  "
                f"{self.pm0[k]:>8.4f}  "
                f"{self.xpd[k]:>9.4f}"
            )