"""
small_signal_model.py

Small-signal stability model for the classical machine representation.

Constructs the linearized state matrix

    Δẋ = A Δx

around a power-flow operating point and provides:

    - eigenvalue / eigenvector analysis
    - damping ratios and oscillation frequencies
    - participation factors (biorthogonal, correctly normalized)
    - mode shapes
    - stability assessment (with COI-mode tolerance)
    - critical mode identification
    - inter-area vs. local mode classification

State vector (interleaved, identical to ClassicalMachineModel):

    x = [δ₁, ω₁, δ₂, ω₂, ..., δₙ, ωₙ]

State matrix structure:

        | 0     I  |
    A = |           |
        | K/M  -D/M |

where K is the synchronizing torque coefficient matrix:

    Kᵢⱼ = Eᵢ Eⱼ Bᵢⱼ cos(δᵢ⁰ − δⱼ⁰)   for i ≠ j
    Kᵢᵢ = −Σⱼ≠ᵢ Kᵢⱼ                   (row-sum = 0 → COI mode)

References
----------
Kundur — Power System Stability and Control (Ch. 12)
Sauer & Pai — Power System Dynamics and Stability
"""

import numpy as np


class SmallSignalModel:

    def __init__(self, machine_model):

        self.machine = machine_model
        self.ng      = machine_model.ng

        self.A             = None
        self.eigvals       = None
        self.right_eigvecs = None   # columns = right eigenvectors  A v = λ v
        self.left_eigvecs  = None   # rows    = left eigenvectors   wᵀ A = λ wᵀ
        self.participation = None

        # Tolerance for declaring the COI (zero) eigenvalue as non-destabilizing
        self._zero_tol = 1e-4

    # ======================================================
    # BUILD STATE MATRIX
    # ======================================================

    def build_state_matrix(self):
        """
        Assemble the 2ng × 2ng linearized state matrix.

        Layout:
            even indices 2i   ↔ δᵢ
            odd  indices 2i+1 ↔ ωᵢ

        Blocks:
            A[2i,   2i+1] = 1           (δ̇ = ω)
            A[2i+1, 2j  ] = Kᵢⱼ / Mᵢ   (sync torque, j≠i)
            A[2i+1, 2i  ] = −Σⱼ≠ᵢ Kᵢⱼ / Mᵢ  (self-term)
            A[2i+1, 2i+1] = −Dᵢ / Mᵢ   (damping)

        The row-sum-zero property of K guarantees one zero eigenvalue
        (the COI / rigid-body mode), which is not a physical instability.
        """
        ng    = self.ng
        B     = self.machine.build_coupling_matrix()
        delta = self.machine.delta0
        M     = self.machine.M
        D     = self.machine.D
        E     = self.machine.E

        A = np.zeros((2 * ng, 2 * ng))

        for i in range(ng):

            # δ̇ᵢ = ωᵢ
            A[2 * i, 2 * i + 1] = 1.0

            for j in range(ng):
                if i == j:
                    continue

                Kij = E[i] * E[j] * B[i, j] * np.cos(delta[i] - delta[j])

                # Off-diagonal coupling:  ω̇ᵢ contribution from δⱼ
                A[2 * i + 1, 2 * j] += Kij / M[i]

                # Self-term (negative sum):  ω̇ᵢ contribution from δᵢ
                A[2 * i + 1, 2 * i] -= Kij / M[i]

            # Damping
            A[2 * i + 1, 2 * i + 1] = -D[i] / M[i]

        self.A = A
        return A

    # ======================================================
    # EIGENVALUE ANALYSIS
    # ======================================================

    def eigen_analysis(self):
        """
        Compute eigenvalues and left/right eigenvectors.

        BUG FIX (previous version):
        ───────────────────────────
        The old code called np.linalg.eig(A) and np.linalg.eig(A.T)
        separately.  The resulting eigenvectors are NOT ordered to match
        each other — numpy's eig() may return eigenvalues in different
        permutations for A and A.T, so the biorthogonality condition

            wᵢᵀ vⱼ = δᵢⱼ

        was not guaranteed.  Participation factors Pᵢⱼ = wᵢ[k] · vⱼ[k]
        were therefore incorrect.

        FIX:
        ────
        Compute right eigenvectors from eig(A), then obtain left
        eigenvectors as rows of inv(Vr).  This gives the unique
        biorthonormal set: Vl = inv(Vr), so Vl @ Vr = I by construction.
        """
        if self.A is None:
            self.build_state_matrix()

        eigvals, Vr = np.linalg.eig(self.A)

        # Sort by imaginary part magnitude (oscillatory modes first)
        idx = np.argsort(-np.abs(np.imag(eigvals)))
        eigvals = eigvals[idx]
        Vr      = Vr[:, idx]

        # Left eigenvectors: rows of inv(Vr)
        # Condition number check — warn if matrix is near-singular
        cond = np.linalg.cond(Vr)
        if cond > 1e10:
            import warnings
            warnings.warn(
                f"Right eigenvector matrix is ill-conditioned (cond={cond:.2e}). "
                "Participation factors may be inaccurate.",
                RuntimeWarning,
                stacklevel=2,
            )

        Vl = np.linalg.inv(Vr)   # rows are left eigenvectors

        self.eigvals       = eigvals
        self.right_eigvecs = Vr
        self.left_eigvecs  = Vl   # shape (2ng, 2ng); row k = left eigvec k

        return eigvals, Vr

    # ======================================================
    # DAMPING RATIOS
    # ======================================================

    def damping_ratios(self):
        """
        Compute modal damping ratios.

        For λ = σ ± jω:

                 −σ
            ζ = ────────    (positive = stable, negative = unstable)
                √(σ² + ω²)

        Special cases:
        ──────────────
        Real eigenvalue (ω = 0):
            λ = σ < 0  →  ζ = 1.0   (overdamped, stable)
            λ = σ > 0  →  ζ = −1.0  (unstable)
            λ = 0      →  ζ = nan   (COI mode, not a stability indicator)

        Returns
        -------
        zeta : ndarray, shape (2ng,)
        """
        if self.eigvals is None:
            self.eigen_analysis()

        zeta = np.empty(len(self.eigvals))

        for k, lam in enumerate(self.eigvals):
            sigma = np.real(lam)
            omega = np.imag(lam)
            denom = np.sqrt(sigma ** 2 + omega ** 2)

            if denom < self._zero_tol:
                # COI / zero mode
                zeta[k] = np.nan
            elif abs(omega) < self._zero_tol:
                # Real (non-oscillatory) mode
                zeta[k] = 1.0 if sigma < 0 else -1.0
            else:
                zeta[k] = -sigma / denom

        return zeta

    # ======================================================
    # PARTICIPATION FACTORS
    # ======================================================

    def participation_factors(self):
        """
        Compute the participation factor matrix.

            P[k, j] = |Vl[j, k]| · |Vr[k, j]|

        where:
            Vr[:,j]  = j-th right eigenvector   (column of Vr)
            Vl[j,:]  = j-th left eigenvector    (row of inv(Vr))

        P[k,j] measures how strongly state variable k participates
        in mode j.  Each column sums to ng (before normalization).

        BUG FIX (previous version):
        ───────────────────────────
        The old code used `Vl.T * Vr` (elementwise product of two
        matrices from separate eig() calls).  This is wrong because:
            1. Vl from eig(A.T) may have a different column ordering
               than Vr from eig(A).
            2. The product `abs(Vl.T) * abs(Vr)` mixes eigenvectors
               from different modes.
        The correct formula uses the SAME eigenvector decomposition,
        with Vl = inv(Vr).

        Returns
        -------
        P : ndarray, shape (2ng, 2ng)
            P[state_index, mode_index]
        """
        if self.eigvals is None:
            self.eigen_analysis()

        Vr = self.right_eigvecs   # (2ng, 2ng), columns = right eigvecs
        Vl = self.left_eigvecs    # (2ng, 2ng), rows    = left  eigvecs

        # P[k, j] = |left_eigvec_j[k]| * |right_eigvec_j[k]|
        #         = |Vl[j, k]| * |Vr[k, j]|
        P = np.abs(Vl.T) * np.abs(Vr)

        self.participation = P
        return P

    # ======================================================
    # MODE SHAPES
    # ======================================================

    def mode_shapes(self, mode_index):
        """
        Return the mode shape (right eigenvector) for a given mode,
        separated into angle and speed components.

        Parameters
        ----------
        mode_index : int  (0-based)

        Returns
        -------
        dict with keys:
            'delta' : complex array, shape (ng,)  — angle components
            'omega' : complex array, shape (ng,)  — speed components
            'magnitude_delta' : float array
            'phase_delta'     : float array [deg]
        """
        if self.right_eigvecs is None:
            self.eigen_analysis()

        v = self.right_eigvecs[:, mode_index]

        delta_components = v[0::2]
        omega_components = v[1::2]

        return {
            "delta"           : delta_components,
            "omega"           : omega_components,
            "magnitude_delta" : np.abs(delta_components),
            "phase_delta"     : np.degrees(np.angle(delta_components)),
        }

    # ======================================================
    # STABILITY ANALYSIS
    # ======================================================

    def stability_analysis(self):
        """
        Assess small-signal stability.

        BUG FIX (previous version):
        ───────────────────────────
        The zero eigenvalue (COI/rigid-body mode) always has real part
        = 0.0 exactly.  The old code reported max_real = 0.0 and
        incorrectly flagged the system as unstable whenever a zero
        eigenvalue was present.

        FIX:
        ────
        Exclude eigenvalues whose magnitude is below _zero_tol (i.e.,
        the COI mode) from the stability test.  A system is stable if
        all remaining eigenvalues have strictly negative real part.

        Returns
        -------
        dict:
            stable        : bool
            max_real_part : float  (excluding COI mode)
            n_oscillatory : int    (complex conjugate pairs)
            n_real        : int    (real, non-COI eigenvalues)
            n_zero        : int    (COI / near-zero modes)
            eigenvalues   : complex array
        """
        if self.eigvals is None:
            self.eigen_analysis()

        physical = np.array([
            lam for lam in self.eigvals
            if np.abs(lam) > self._zero_tol
        ])

        max_real  = float(np.max(np.real(physical))) if len(physical) else 0.0
        n_zero    = int(np.sum(np.abs(self.eigvals) < self._zero_tol))
        n_complex = int(np.sum(np.abs(np.imag(self.eigvals)) > self._zero_tol))
        n_real    = len(self.eigvals) - n_zero - n_complex

        return {
            "stable"        : max_real < 0,
            "max_real_part" : max_real,
            "n_oscillatory" : n_complex // 2,   # conjugate pairs
            "n_real"        : n_real,
            "n_zero"        : n_zero,
            "eigenvalues"   : self.eigvals,
        }

    # ======================================================
    # CRITICAL MODE IDENTIFICATION
    # ======================================================

    def critical_modes(self, zeta_threshold=0.05):
        """
        Identify oscillatory modes with damping ratio below threshold.

        Per IEEE/industry convention, ζ < 0.05 (5%) is considered
        poorly damped and requires attention.

        Parameters
        ----------
        zeta_threshold : float  (default 0.05)

        Returns
        -------
        list of dicts, one per critical mode:
            mode_index  : int
            eigenvalue  : complex
            frequency   : float [Hz]
            damping     : float
            top_states  : list of (state_label, participation_value)
        """
        if self.eigvals is None:
            self.eigen_analysis()

        zeta = self.damping_ratios()
        P    = self.participation_factors()
        ng   = self.ng

        state_labels = []
        for i, bus in enumerate(self.machine.generators):
            state_labels.append(f"δ{i+1}(Bus{bus.bus_id})")
            state_labels.append(f"ω{i+1}(Bus{bus.bus_id})")

        critical = []
        seen_pairs = set()

        for k, (lam, z) in enumerate(zip(self.eigvals, zeta)):
            if np.isnan(z):
                continue
            if abs(np.imag(lam)) < self._zero_tol:
                continue          # skip real modes
            if z >= zeta_threshold:
                continue          # adequately damped

            # Avoid double-counting conjugate pairs
            key = round(abs(np.imag(lam)), 4)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)

            freq = abs(np.imag(lam)) / (2 * np.pi)

            # Top 3 participating states
            pf_col    = P[:, k]
            top_idx   = np.argsort(pf_col)[::-1][:3]
            top_states = [
                (state_labels[idx], float(pf_col[idx]))
                for idx in top_idx
            ]

            critical.append({
                "mode_index" : k,
                "eigenvalue" : lam,
                "frequency"  : freq,
                "damping"    : z,
                "top_states" : top_states,
            })

        # Sort by damping (worst first)
        critical.sort(key=lambda d: d["damping"])
        return critical

    # ======================================================
    # INTER-AREA vs. LOCAL MODE CLASSIFICATION
    # ======================================================

    def classify_modes(self):
        """
        Classify oscillatory modes as inter-area or local.

        Heuristic (Kundur, Ch. 12):
            f < 0.7 Hz  →  inter-area mode   (multiple machines swing together)
            f ≥ 0.7 Hz  →  local mode        (one or two machines swing against system)

        Returns
        -------
        list of dicts per conjugate pair with keys:
            frequency, damping, type ('inter-area' | 'local'), eigenvalue
        """
        if self.eigvals is None:
            self.eigen_analysis()

        zeta     = self.damping_ratios()
        results  = []
        seen     = set()

        for k, lam in enumerate(self.eigvals):
            if abs(np.imag(lam)) < self._zero_tol:
                continue
            freq = abs(np.imag(lam)) / (2 * np.pi)
            key  = round(freq, 4)
            if key in seen:
                continue
            seen.add(key)

            results.append({
                "eigenvalue" : lam,
                "frequency"  : freq,
                "damping"    : float(zeta[k]) if not np.isnan(zeta[k]) else np.nan,
                "type"       : "inter-area" if freq < 0.7 else "local",
            })

        results.sort(key=lambda d: d["frequency"])
        return results

    # ======================================================
    # MODE REPORT (console)
    # ======================================================

    def mode_report(self):
        """
        Print a formatted modal summary to stdout.

        Columns:  mode index | eigenvalue | frequency [Hz] | damping ratio | stability flag
        """
        if self.eigvals is None:
            self.eigen_analysis()

        zeta = self.damping_ratios()

        print()
        print("=" * 72)
        print("SMALL SIGNAL MODES")
        print("=" * 72)
        print(f"{'Mode':>4}  {'Eigenvalue':>26}  {'f (Hz)':>7}  {'ζ':>7}  {'Status'}")
        print("-" * 72)

        for k, lam in enumerate(self.eigvals):
            freq = abs(np.imag(lam)) / (2 * np.pi)
            z    = zeta[k]
            mag  = abs(lam)

            if mag < self._zero_tol:
                status = "COI (reference)"
                z_str  = "   —"
            elif np.isnan(z):
                status = "real"
                z_str  = "   —"
            elif z < 0:
                status = "*** UNSTABLE ***"
                z_str  = f"{z:7.4f}"
            elif z < 0.03:
                status = "! poorly damped"
                z_str  = f"{z:7.4f}"
            elif z < 0.05:
                status = "low damping"
                z_str  = f"{z:7.4f}"
            else:
                status = "OK"
                z_str  = f"{z:7.4f}"

            print(
                f"{k+1:>4}  {lam.real:+10.4f}{lam.imag:+10.4f}j  "
                f"{freq:7.3f}  {z_str}  {status}"
            )

        print()

    # ======================================================
    # CRITICAL MODE REPORT (console)
    # ======================================================

    def critical_mode_report(self, zeta_threshold=0.05):
        """
        Print a detailed report on poorly damped modes.
        """
        modes = self.critical_modes(zeta_threshold)

        print()
        print("=" * 60)
        print(f"CRITICAL MODES  (ζ < {zeta_threshold:.0%})")
        print("=" * 60)

        if not modes:
            print(f"  None found — all oscillatory modes have ζ ≥ {zeta_threshold:.0%}")
            return

        for m in modes:
            print(
                f"\n  Mode {m['mode_index']+1}: "
                f"λ = {m['eigenvalue'].real:+.4f}{m['eigenvalue'].imag:+.4f}j  "
                f"f = {m['frequency']:.3f} Hz  "
                f"ζ = {m['damping']:.4f}"
            )
            print("  Top participating states:")
            for label, pf in m["top_states"]:
                bar = "█" * int(pf / max(s for _, s in m["top_states"]) * 20)
                print(f"    {label:20s}  {pf:.4f}  {bar}")

    # ======================================================
    # INTER-AREA MODE REPORT (console)
    # ======================================================

    def inter_area_report(self):
        """
        Print a classification of inter-area vs. local modes.
        """
        modes = self.classify_modes()

        print()
        print("=" * 55)
        print("MODE CLASSIFICATION")
        print("=" * 55)
        print(f"  {'f (Hz)':>7}  {'ζ':>7}  {'Type':>12}")
        print("-" * 55)

        for m in modes:
            z_str = f"{m['damping']:.4f}" if not np.isnan(m["damping"]) else "  —"
            print(f"  {m['frequency']:>7.3f}  {z_str:>7}  {m['type']:>12}")