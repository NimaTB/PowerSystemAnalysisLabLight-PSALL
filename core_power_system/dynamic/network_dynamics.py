"""
network_dynamics.py

Generic network dynamics object.

Supports:

    x_dot = f(x,u,case)

and

    x_dot = A x + B u
    y     = C x + D u

for PowerSystemCase-based dynamical systems.
"""

import numpy as np

from scipy.integrate import solve_ivp


class NetworkDynamics:
    """
    Generic power system dynamical system.

    Replaces the previous graph-based implementation.
    All topology and matrix construction is delegated
    to PowerSystemCase.
    """

    def __init__(
        self,
        case,
        is_classical=True,
        A=None,
        B=None,
        C=None,
        D=None,
    ):
        """
        Parameters
        ----------
        case : PowerSystemCase
            Power system topology and data object.

        A : ndarray
            State matrix.

        B : ndarray
            Input matrix.

        C : ndarray
            Output matrix.

        D : ndarray
            Feedthrough matrix.
        """

        self.case = case
        self.is_classical = is_classical
        self.A = A
        self.B = B
        self.C = C
        self.D = D

        self.f = None
        self.h = None

        self.eigvals = None
        self.eigvecs = None

        # simulation history
        self.t_history = None
        self.x_history = None
        self.input_history = None
        self.output_history = None

    # ======================================================
    # CONVENIENCE PROPERTIES
    # ======================================================

    @property
    def n_buses(self) -> int:
        return self.case.n

    # ======================================================
    # NONLINEAR MODEL
    # ======================================================

    def set_dynamics(
        self,
        f,
    ):
        """
        Set nonlinear dynamics.

        x_dot = f(x, u, case)
        """

        self.f = f

    def set_output(
        self,
        h,
    ):
        """
        Set output equation.

        y = h(x, u, case)
        """

        self.h = h

    # ======================================================
    # STATE SPACE CONSTRUCTION
    # ======================================================

    def build_state_space_model(
        self,
        A,
        B=None,
    ):
        """
        Set A (and optionally B) directly.
        """

        self.A = np.asarray(A)

        if B is None:
            B = np.zeros(
                (
                    self.A.shape[0],
                    1,
                )
            )

        self.B = np.asarray(B)

        return self.A, self.B

    def set_linear_model(
        self,
        A,
        B,
        C=None,
        D=None,
    ):
        """
        Set full linear state-space model.
        """

        self.A = np.asarray(A)
        self.B = np.asarray(B)
        self.C = C
        self.D = D

    # ======================================================
    # SIMULATION
    # ======================================================

    def simulate_linear(
        self,
        x0,
        u,
        t_span,
        t_eval,
    ):
        """
        Integrate x_dot = A x + B u.
        Stores t_history and x_history for plotting.
        """

        sol = solve_ivp(
            lambda t, x: self.A @ x + self.B @ u,
            t_span=t_span,
            y0=x0,
            t_eval=t_eval,
        )

        self.t_history = sol.t
        self.x_history = sol.y.T

        return sol

    def simulate_nonlinear(
        self,
        x0,
        u,
        t_span,
        t_eval,
    ):
        """
        Integrate nonlinear dynamics x_dot = f(x, u, case).
        """

        def rhs(t, x):
            return self.f(
                x,
                u,
                self.case,
            )

        sol = solve_ivp(
            rhs,
            t_span,
            x0,
            t_eval=t_eval,
        )

        self.t_history = sol.t
        self.x_history = sol.y.T

        return sol

    # ======================================================
    # EQUILIBRIUM
    # ======================================================

    def equilibrium(
        self,
        u,
    ):
        """
        Solve A x = -B u for the equilibrium state.
        """

        rhs = -self.B @ u

        return np.linalg.solve(self.A, rhs)

    # ======================================================
    # SPECTRAL ANALYSIS
    # ======================================================

    def spectral_decomposition(self):
        """
        Compute A = V Λ V⁻¹.
        """

        eigvals, eigvecs = np.linalg.eig(self.A)

        self.eigvals = eigvals
        self.eigvecs = eigvecs

        return eigvals, eigvecs

    def modal_coordinates(self, x):
        """
        z = V⁻¹ x
        """

        if self.eigvecs is None:
            self.spectral_decomposition()

        return np.linalg.inv(self.eigvecs) @ x

    def state_from_modes(self, z):
        """
        x = V z
        """

        if self.eigvecs is None:
            self.spectral_decomposition()

        return self.eigvecs @ z

    # ======================================================
    # STABILITY
    # ======================================================

    def stability_analysis(self):
        """
        Analyze eigenvalue stability.
        Returns dict with stable flag and max real part.
        """

        if self.eigvals is None:
            self.spectral_decomposition()

        real_parts = np.real(self.eigvals)
        max_real = np.max(real_parts)

        return {
            "stable": max_real < 0,
            "max_real_part": max_real,
            "eigenvalues": self.eigvals,
        }

    # ======================================================
    # CONTROLLABILITY
    # ======================================================

    def controllability_matrix(self):
        """
        Build Kalman controllability matrix
        [B, AB, A²B, ...].
        """

        n = self.A.shape[0]
        Cmat = self.B.copy()
        Ak = np.eye(n)

        for _ in range(1, n):
            Ak = Ak @ self.A
            Cmat = np.hstack((Cmat, Ak @ self.B))

        return Cmat

    def controllability_rank(self):
        """
        Rank of the controllability matrix.
        """

        return np.linalg.matrix_rank(
            self.controllability_matrix()
        )

    # ======================================================
    # OBSERVABILITY
    # ======================================================

    def observability_matrix(self):
        """
        Build Kalman observability matrix
        [C; CA; CA²; ...].
        """

        n = self.A.shape[0]
        Omat = self.C.copy()
        Ak = np.eye(n)

        for _ in range(1, n):
            Ak = Ak @ self.A
            Omat = np.vstack((Omat, self.C @ Ak))

        return Omat

    def observability_rank(self):
        """
        Rank of the observability matrix.
        """

        return np.linalg.matrix_rank(
            self.observability_matrix()
        )

    # ======================================================
    # GRAPH MODELS
    # All topology delegated to PowerSystemCase.
    # ======================================================

    def build_consensus_model(self):
        """
        x_dot = -L x

        First-order consensus over the power system graph.
        """

        L = self.case.laplacian()
        n = L.shape[0]

        self.A = -L
        self.B = np.zeros((n, n))
        self.C = np.eye(n)
        self.D = np.zeros((n, n))

    def build_diffusion_model(self, kappa=1.0):
        """
        x_dot = -kappa L x
        """

        L = self.case.laplacian()
        n = L.shape[0]

        self.A = -kappa * L
        self.B = np.zeros((n, n))
        self.C = np.eye(n)
        self.D = np.zeros((n, n))

    def build_laplacian_control_model(self, B):
        """
        x_dot = -L x + B u
        """

        L = self.case.laplacian()
        n = L.shape[0]

        self.A = -L
        self.B = B
        self.C = np.eye(n)
        self.D = np.zeros((n, B.shape[1]))

    def build_random_walk_model(self):
        """
        x_dot = -(I - D⁻¹A) x

        Continuous-time random walk on the network.
        """

        A_adj = self.case.adjacency()
        deg = np.sum(A_adj, axis=1)
        Dinv = np.diag(1.0 / np.maximum(deg, 1e-12))
        P = Dinv @ A_adj
        n = A_adj.shape[0]

        self.A = -(np.eye(n) - P)
        self.B = np.zeros((n, n))
        self.C = np.eye(n)
        self.D = np.zeros((n, n))

    def build_second_order_consensus(
        self,
        alpha=0.5,
        beta=1.0,
    ):
        """
        Second-order consensus:

            x_dot = v
            v_dot = -alpha v - beta L x
        """

        L = self.case.laplacian()
        n = L.shape[0]

        self.A = np.block([
            [np.zeros((n, n)), np.eye(n)],
            [-beta * L,        -alpha * np.eye(n)],
        ])
        self.B = np.zeros((2 * n, n))
        self.C = np.eye(2 * n)
        self.D = np.zeros((2 * n, n))

    def build_dc_power_model(self):
        """
        DC power flow dynamics:

            theta_dot = -L_B theta + P

        Uses the DC susceptance matrix (B-matrix)
        from PowerSystemCase.
        """

        Lb = self.case.build_bbus_dc()
        n = Lb.shape[0]

        self.A = -Lb
        self.B = np.eye(n)
        self.C = np.eye(n)
        self.D = np.zeros((n, n))

    def build_swing_equation_model(self, M, D):
        """
        Linear swing-equation model.

            theta_dot = omega
            omega_dot = -M⁻¹ Lb theta - M⁻¹ D omega + M⁻¹ Pm

        State vector: x = [theta; omega]
        Input:        u = Pm (mechanical power)

        Parameters
        ----------
        M : array-like, shape (n,)
            Per-bus inertia constants.

        D : array-like, shape (n,)
            Per-bus damping coefficients.
        """

        # Network stiffness matrix (weighted Laplacian)
        # built from branch susceptances via PowerSystemCase
        Lb = self.case.build_bbus_dc()
        n = Lb.shape[0]

        M = np.asarray(M)
        D = np.asarray(D)

        Minv = np.diag(1.0 / M)

        # State matrix
        #
        #      | 0        I    |
        # A =  |               |
        #      | -M⁻¹Lb  -M⁻¹D |
        #
        self.A = np.block([
            [np.zeros((n, n)), np.eye(n)       ],
            [-Minv @ Lb,       -Minv @ np.diag(D)],
        ])

        # Input matrix: power enters only omega equations
        #
        #      | 0   |
        # B =  |     |
        #      | M⁻¹ |
        #
        self.B = np.vstack([
            np.zeros((n, n)),
            Minv,
        ])

        # Full-state output
        self.C = np.eye(2 * n)
        self.D = np.zeros((2 * n, n))

    def build_epidemic_model(
        self,
        beta=1.0,
        delta=1.0,
    ):
        """
        Linearized SIS epidemic model on the network.

            x_dot = (beta * A - delta * I) x
        """

        A_adj = self.case.adjacency()
        n = A_adj.shape[0]

        self.A = beta * A_adj - delta * np.eye(n)
        self.B = np.zeros((n, n))
        self.C = np.eye(n)
        self.D = np.zeros((n, n))

    def build_linear_model(
        self,
        A,
        B=None,
        C=None,
        D=None,
    ):
        """
        Generic state-space model with explicit matrices.
        """

        self.A = np.asarray(A)
        n = self.A.shape[0]

        self.B = (
            np.zeros((n, n))
            if B is None
            else np.asarray(B)
        )

        self.C = (
            np.eye(n)
            if C is None
            else np.asarray(C)
        )

        self.D = (
            np.zeros((self.C.shape[0], self.B.shape[1]))
            if D is None
            else np.asarray(D)
        )

    # ======================================================
    # EQUILIBRIUM FLOWS
    # ======================================================

    def equilibrium_flows(self, injection):
        """
        Compute branch flows at equilibrium.

            F = W B^T L⁺ P
        """

        incidence = self.case.incidence()
        W = self.case.weight_matrix()
        L = self.case.laplacian()
        Lp = np.linalg.pinv(L)

        injection = np.asarray(injection)

        flows = W @ incidence.T @ Lp @ injection

        return flows