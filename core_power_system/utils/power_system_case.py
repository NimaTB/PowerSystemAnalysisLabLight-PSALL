from typing import Dict

import numpy as np
import networkx as nx

from core_power_system.utils.bus import Bus
from core_power_system.utils.branch import Branch


class PowerSystemCase:

    def __init__(
            self,
            name="case",
            base_mva=100.0,
    ):

        self.b_bus_dc = None
        self.g_bus = None
        self.y_red = None
        self.b_bus = None
        self.y_bus = None
        self._bus_idx = None

        self.name = name
        self.base_mva = base_mva

        self.buses: Dict[int, Bus] = {}
        self.branches: Dict[int, Branch] = {}

        self.bus_orig_to_index = {}
        self.bus_index_to_orig = {}
        self.branch_orig_to_index = {}
        self.branch_index_to_orig = {}

    @property
    def n(self):
        return len(self.buses)

    @property
    def m(self):
        return len(self.branches)

    def bus_count(self):
        return len(self.buses)

    def branch_count(self):
        return len(self.branches)

    def add_bus(self, bus: Bus):

        if bus.idx is None:
            bus.idx = len(self.buses)

        self.buses[bus.bus_id] = bus

        self.bus_orig_to_index[bus.bus_id] = bus.idx
        self.bus_index_to_orig[bus.idx] = bus.bus_id

    def add_edge(self, branch: Branch):

        if branch.idx is None:
            branch.idx = len(self.branches)

        self.branches[branch.branch_id] = branch

        self.branch_orig_to_index[branch.branch_id] = branch.idx
        self.branch_index_to_orig[branch.idx] = branch.branch_id

    def to_networkx(
        self,
    ):
        """
        Export to NetworkX graph.
        """

        G = nx.DiGraph()

        for bus in self.buses.values():

            G.add_node(bus.bus_id)

        for branch in self.branches.values():

            G.add_edge(branch.from_bus, branch.to_bus, weight=branch.weight)

        return G

    # =====================================================
    # BUS GROUPS
    # =====================================================

    def slack_bus(self):

        for bus in self.buses.values():
            if bus.bus_type.upper() == "SLACK":
                return bus
        raise ValueError("No slack bus defined.")

    def generator_buses(self):

        generator_buses = [bus for bus in self.buses.values() if bus.bus_type.upper() in ["SLACK", "PV"]]

        return generator_buses

    def load_buses(self):

        load_buses = [bus for bus in self.buses.values() if bus.bus_type.upper() == "PQ"]

        return load_buses

    # =====================================================
    # INDEX MAPS
    # =====================================================

    def bus_index_map(self):

        bus_index_map = {bus.bus_id: idx for idx, bus in enumerate(sorted(self.buses.values(),
                                                                          key=lambda b: b.bus_id))}
        return bus_index_map

    def inverse_bus_map(self):

        inverse_bus_map = {idx: bus_id for bus_id, idx in self.bus_index_map().items()}

        return inverse_bus_map

    def bus_order(self):

        return sorted(self.buses.keys())

    def bus_idx(self, bus_id):

        return self.bus_order().index(bus_id)

    def build_index_maps(self):

        self._bus_idx = {}

        for k, bus_id in enumerate(sorted(self.buses.keys())):
            self._bus_idx[bus_id] = k

    # =====================================================
    # BUS TYPE INDICES
    # =====================================================

    def slack_index(self):

        bus_map = self.bus_index_map()

        return bus_map[self.slack_bus().bus_id]

    def pv_indices(self):

        bus_map = self.bus_index_map()

        pv_indices = [bus_map[bus.bus_id] for bus in self.buses.values() if bus.bus_type.upper() == "PV"]

        return pv_indices

    def pq_indices(self):

        bus_map = self.bus_index_map()

        pq_indices = [bus_map[bus.bus_id] for bus in self.buses.values() if bus.bus_type.upper() == "PQ"]

        return pq_indices

    # =====================================================
    # STATE VECTORS
    # =====================================================

    def voltage_magnitude_vector(self):

        n = self.bus_count()

        vm = np.zeros(n)

        bus_map = self.bus_index_map()

        for bus in self.buses.values():
            idx = bus_map[bus.bus_id]

            vm[idx] = bus.vm

        return vm

    def voltage_angle_vector(self):

        n = self.bus_count()

        theta = np.zeros(n)

        bus_map = self.bus_index_map()

        for bus in self.buses.values():
            idx = bus_map[bus.bus_id]

            theta[idx] = np.deg2rad(bus.va)

        return theta

    # =====================================================
    # POWER INJECTIONS
    # =====================================================

    def p_injection_vector(self):

        return np.array([bus.p_inj for bus in self.buses.values()])

    def q_injection_vector(self):

        return np.array([bus.q_inj for bus in self.buses.values()])

    # =====================================================
    # YBUS
    # =====================================================

    def build_ybus(self):

        n = self.bus_count()

        Y = np.zeros((n, n), dtype=complex)

        bus_map = self.bus_index_map()

        for bus in self.buses.values():
            i = bus_map[bus.bus_id]

            gs = bus.gs
            bs = bus.bs

            Y[i, i] += complex(gs, bs)


        for branch in self.branches.values():

            i = bus_map[branch.from_bus]
            j = bus_map[branch.to_bus]

            r = branch.r
            x = branch.x

            b = branch.b

            tap = branch.tap

            if tap == 0.0:
                tap = 1.0

            z = complex(r, x)
            y = 1.0 / z
            ysh = 1j * b / 2.0

            # =================================
            # DIAGONALS
            # =================================

            Y[i, i] += (y / tap ** 2 + ysh)
            Y[j, j] += (y + ysh)

            # =================================
            # OFF DIAGONALS
            # =================================

            Y[i, j] -= (y / tap)
            Y[j, i] -= (y / tap)

        self.y_bus = Y

        return Y

    def build_reduced_ybus(self):
        """
        Build generator internal reduced admittance matrix.

        Procedure
        ---------

        1. Build network Ybus.

        2. Add one internal generator node
           behind transient reactance Xd'.

        3. Form augmented Y matrix.

        4. Kron reduce all non-generator nodes.

        Returns
        -------
        Yred : (ng x ng)
            Reduced admittance matrix between
            generator internal buses.
        """

        #
        # Original network
        #

        Ybus = self.build_ybus()

        generators = self.generator_buses()

        ng = len(generators)

        nb = self.bus_count()

        # Augmented matrix
        # [ network buses ]
        # [ generator emf ]

        Yaug = np.zeros((nb + ng, nb + ng), dtype=complex)

        # copy network
        Yaug[:nb, :nb] = Ybus

        # add generator transient reactances

        for k, gen in enumerate(generators):
            bus_idx = gen.idx

            xpd = getattr(gen, "xpd", 0.2)

            ygen = 1.0 / (1j * xpd)

            emf_idx = nb + k

            # connection:
            # -----------
            # internal bus
            #     |
            #   jX'd
            #     |
            # terminal bus

            Yaug[bus_idx, bus_idx] += ygen
            Yaug[emf_idx, emf_idx] += ygen
            Yaug[bus_idx, emf_idx] -= ygen
            Yaug[emf_idx, bus_idx] -= ygen

        # partition
        # ----------------
        # retained:
        #   internal generator buses
        # eliminated:
        #   physical network buses

        keep = list(range(nb, nb + ng))
        elim = list(range(nb))

        Ygg = Yaug[np.ix_(keep, keep)]
        Ygl = Yaug[np.ix_(keep, elim)]
        Ylg = Yaug[np.ix_(elim, keep)]
        Yll = Yaug[np.ix_(elim, elim)]

        # Kron reduction
        # -------------------

        Yred = (Ygg - Ygl @ np.linalg.inv(Yll) @ Ylg)

        self.y_red = Yred

        return Yred

    # =====================================================
    # NETWORK MATRICES
    # =====================================================

    def build_bbus(self):

        if self.y_bus is None:
            self.build_ybus()

        self.b_bus = np.imag(self.y_bus)

        return self.b_bus

    def build_gbus(self):
        if self.y_bus is None:
            self.build_ybus()

        self.g_bus = np.real(self.y_bus)

    def build_bbus_dc(self):
        """
        DC approximation B-matrix.
        B[i,i] += 1/x,  B[i,j] -= 1/x
        Uses branch reactance only — no shunt, no tap, no line charging.
        """
        n = self.bus_count()

        B = np.zeros((n, n))

        bus_map = self.bus_index_map()

        for bus in self.buses.values():
            i = bus_map[bus.bus_id]
            B[i, i] += bus.bs

        for branch in self.branches.values():

            i = self.bus_idx(branch.from_bus)
            j = self.bus_idx(branch.to_bus)

            x = branch.x

            if abs(x) < 1e-12:
                raise ValueError(
                    f"Branch {branch.branch_id} has x = 0"
                )

            b = 1.0 / x

            B[i, i] += b
            B[j, j] += b

            B[i, j] -= b
            B[j, i] -= b
        
        self.b_bus_dc = B
        
        return self.b_bus_dc 
    
    # =====================================================
    # UPDATE BUS STATES
    # =====================================================

    def update_bus_voltages(self, vm, va):

        bus_map = self.bus_index_map()

        for bus in self.buses.values():
            idx = bus_map[bus.bus_id]
            bus.vm = float(vm[idx])
            bus.va = float(va[idx])

    # ======================================================
    # ADJACENCY MATRIX
    # ======================================================

    def adjacency(self) -> np.ndarray:
        """
        Binary adjacency matrix.
        """
        A = np.zeros((self.n, self.n), dtype=float)

        for branch in self.branches.values():
            i = self.buses[branch.from_bus].idx
            j = self.buses[branch.to_bus].idx

            A[i, j] = 1.0
            A[j, i] = 1.0

        return A

    # ======================================================
    # INCIDENCE MATRIX
    # ======================================================

    def incidence(self) -> np.ndarray:
        """
        Bus-Branch incidence matrix.
        """
        A_inc = np.zeros((self.n, self.m), dtype=float)

        for branch in self.branches.values():
            l = branch.idx

            i = self.buses[branch.from_bus].idx
            j = self.buses[branch.to_bus].idx

            A_inc[i, l] = 1.0
            A_inc[j, l] = -1.0

        return A_inc

    # ======================================================
    # BRANCH WEIGHT MATRIX
    # ======================================================

    def weight_matrix(self) -> np.ndarray:
        """
        Diagonal branch weight matrix.
        """
        W = np.zeros((self.m, self.m), dtype=float)

        for branch in self.branches.values():
            W[branch.idx, branch.idx] = branch.weight

        return W

    # ======================================================
    # LAPLACIAN
    # ======================================================

    def laplacian(self) -> np.ndarray:
        """
        Weighted graph Laplacian.
        L = A_inc W A_inc^T
        """

        A_inc = self.incidence()

        W = self.weight_matrix()

        return A_inc @ W @ A_inc.T

    # ======================================================
    # LAPLACIAN PSEUDOINVERSE
    # ======================================================

    def laplacian_pinv(self) -> np.ndarray:
        """
        Moore-Penrose pseudoinverse.
        """

        L = self.laplacian()

        return np.linalg.pinv(L)

    # =====================================================
    # SUMMARY
    # =====================================================

    def summary(self):

        print(
            "\n================================="
        )

        print(
            f"PF CASE : {self.name}"
        )

        print(
            "================================="
        )

        print(
            f"Base MVA : {self.base_mva}"
        )

        print(
            f"Buses    : {self.bus_count()}"
        )

        print(
            f"Branches : {self.branch_count()}"
        )

        print(
            f"Slack Bus : "
            f"{self.slack_bus().bus_id}"
        )

        print(
            f"PV Buses : "
            f"{len(self.pv_indices())}"
        )

        print(
            f"PQ Buses : "
            f"{len(self.pq_indices())}"
        )

        print(
            "=================================\n"
        )

    # =====================================================
    # VALIDATION
    # =====================================================

    def validate(self):

        if self.bus_count() == 0:
            raise ValueError(
                "No buses found."
            )

        if self.branch_count() == 0:
            raise ValueError(
                "No branches found."
            )

        slack_count = 0

        for bus in self.buses.values():

            if bus.bus_type.upper() == "SLACK":
                slack_count += 1

        if slack_count != 1:
            raise ValueError(
                "Exactly one slack bus required."
            )

        print(
            "PFCase validation passed."
        )


if __name__ == "__main__":

    import numpy as np
    from core_power_system.utils.bus import Bus
    from core_power_system.utils.branch import Branch

    print("\n" + "=" * 50)
    print("PowerSystemCase — Method Runner")
    print("=" * 50)

    # --------------------------------------------------
    # BUILD A SIMPLE 3-BUS SYSTEM
    # --------------------------------------------------
    #
    #   Bus 1 (SLACK) --- Branch 1 --- Bus 2 (PV)
    #                                      |
    #                                  Branch 2
    #                                      |
    #                                  Bus 3 (PQ)
    #

    case = PowerSystemCase(name="3-bus-test", base_mva=100.0)

    # --- Buses ---
    b1 = Bus(bus_id=1, idx=0, name="Slack-Bus")
    b1.bus_type = "SLACK"
    b1.vm, b1.va = 1.05, 0.0
    b1.pg, b1.pd = 0.5, 0.1
    b1.qg, b1.qd = 0.2, 0.05
    b1.xpd = 0.2

    b2 = Bus(bus_id=2, idx=1, name="Gen-Bus")
    b2.bus_type = "PV"
    b2.vm, b2.va = 1.02, -5.0
    b2.pg, b2.pd = 0.3, 0.15
    b2.qg, b2.qd = 0.1, 0.05
    b2.xpd = 0.25

    b3 = Bus(bus_id=3, idx=2, name="Load-Bus")
    b3.bus_type = "PQ"
    b3.vm, b3.va = 0.98, -10.0
    b3.pg, b3.pd = 0.0, 0.4
    b3.qg, b3.qd = 0.0, 0.2

    for bus in [b1, b2, b3]:
        case.add_bus(bus)

    # --- Branches ---
    br1 = Branch(branch_id=1, from_bus=1, to_bus=2, idx=0, name="Line-1-2")
    br1.r, br1.x, br1.b = 0.01, 0.05, 0.02
    br1.weight = 1.0 / br1.x

    br2 = Branch(branch_id=2, from_bus=2, to_bus=3, idx=1, name="Line-2-3")
    br2.r, br2.x, br2.b = 0.02, 0.08, 0.01
    br2.weight = 1.0 / br2.x

    for branch in [br1, br2]:
        case.add_edge(branch)

    # --------------------------------------------------
    # VALIDATE & SUMMARY
    # --------------------------------------------------

    print("\n[1] validate()")
    case.validate()

    print("\n[2] summary()")
    case.summary()

    # --------------------------------------------------
    # COUNTS & PROPERTIES
    # --------------------------------------------------

    print("[3] Counts")
    assert case.n == 3,            f"Expected n=3, got {case.n}"
    assert case.m == 2,            f"Expected m=2, got {case.m}"
    assert case.bus_count() == 3,  f"Expected bus_count=3"
    assert case.branch_count() == 2, f"Expected branch_count=2"
    print(f"    n={case.n}, m={case.m}  ✓")

    # --------------------------------------------------
    # BUS GROUPS
    # --------------------------------------------------

    print("\n[4] Bus groups")
    slack = case.slack_bus()
    assert slack.bus_id == 1, f"Wrong slack bus: {slack}"
    print(f"    slack_bus()       → {slack}")

    gens = case.generator_buses()
    assert len(gens) == 2, f"Expected 2 generator buses, got {len(gens)}"
    print(f"    generator_buses() → {gens}")

    loads = case.load_buses()
    assert len(loads) == 1, f"Expected 1 load bus, got {len(loads)}"
    print(f"    load_buses()      → {loads}")

    # --------------------------------------------------
    # INDEX MAPS
    # --------------------------------------------------

    print("\n[5] Index maps")
    bim = case.bus_index_map()
    ibm = case.inverse_bus_map()
    bo  = case.bus_order()
    print(f"    bus_index_map()   → {bim}")
    print(f"    inverse_bus_map() → {ibm}")
    print(f"    bus_order()       → {bo}")
    print(f"    bus_idx(2)        → {case.bus_idx(2)}")

    case.build_index_maps()
    print(f"    build_index_maps() _bus_idx → {case._bus_idx}  ✓")

    # --------------------------------------------------
    # BUS TYPE INDICES
    # --------------------------------------------------

    print("\n[6] Bus-type indices")
    print(f"    slack_index() → {case.slack_index()}")
    print(f"    pv_indices()  → {case.pv_indices()}")
    print(f"    pq_indices()  → {case.pq_indices()}")

    # --------------------------------------------------
    # STATE VECTORS
    # --------------------------------------------------

    print("\n[7] State vectors")
    vm_vec = case.voltage_magnitude_vector()
    va_vec = case.voltage_angle_vector()
    print(f"    voltage_magnitude_vector() → {vm_vec}")
    print(f"    voltage_angle_vector()     → {np.degrees(va_vec)} deg")
    assert vm_vec.shape == (3,), "vm shape mismatch"
    assert va_vec.shape == (3,), "va shape mismatch"

    # --------------------------------------------------
    # POWER INJECTIONS
    # --------------------------------------------------

    print("\n[8] Power injections")
    p_inj = case.p_injection_vector()
    q_inj = case.q_injection_vector()
    print(f"    p_injection_vector() → {p_inj}")
    print(f"    q_injection_vector() → {q_inj}")

    # --------------------------------------------------
    # YBUS & DERIVED MATRICES
    # --------------------------------------------------

    print("\n[9] Ybus")
    Y = case.build_ybus()
    print(f"    build_ybus() shape={Y.shape}")
    print(f"    Y =\n{np.round(Y, 4)}")
    assert Y.shape == (3, 3), "Ybus shape mismatch"

    print("\n[10] Bbus / Gbus")
    B = case.build_bbus()
    print(f"    build_bbus() → imag(Y):\n{np.round(B, 4)}")
    case.build_gbus()
    print(f"    build_gbus() → real(Y):\n{np.round(case.g_bus, 4)}")

    print("\n[11] Reduced Ybus (Kron)")
    Yred = case.build_reduced_ybus()
    print(f"    build_reduced_ybus() shape={Yred.shape}")
    print(f"    Yred =\n{np.round(Yred, 4)}")
    assert Yred.shape == (2, 2), "Yred shape mismatch (expect ng x ng)"

    # --------------------------------------------------
    # NETWORK MATRICES
    # --------------------------------------------------

    print("\n[12] Adjacency matrix")
    A = case.adjacency()
    print(f"    adjacency():\n{A}")
    assert A.shape == (3, 3)

    print("\n[13] Incidence matrix")
    Inc = case.incidence()
    print(f"    incidence():\n{Inc}")
    assert Inc.shape == (3, 2)

    print("\n[14] Weight matrix")
    W = case.weight_matrix()
    print(f"    weight_matrix():\n{np.round(W, 4)}")
    assert W.shape == (2, 2)

    print("\n[15] Laplacian")
    L = case.laplacian()
    print(f"    laplacian():\n{np.round(L, 4)}")
    row_sums = L.sum(axis=1)
    assert np.allclose(row_sums, 0, atol=1e-10), f"Laplacian rows should sum to 0: {row_sums}"
    print(f"    Row sums ≈ 0  ✓")

    print("\n[16] Laplacian pseudoinverse")
    Lp = case.laplacian_pinv()
    print(f"    laplacian_pinv() shape={Lp.shape}")
    assert Lp.shape == (3, 3)

    # --------------------------------------------------
    # UPDATE BUS VOLTAGES
    # --------------------------------------------------

    print("\n[17] update_bus_voltages()")
    vm_new = np.array([1.05, 1.01, 0.97])
    va_new = np.deg2rad([0.0, -4.5, -9.8])
    case.update_bus_voltages(vm_new, va_new)
    for bus in case.buses.values():
        print(f"    Bus {bus.bus_id}: vm={bus.vm:.4f}, va={bus.va:.4f} deg")

    # --------------------------------------------------
    # NETWORKX EXPORT
    # --------------------------------------------------

    print("\n[18] to_networkx()")
    G = case.to_networkx()
    print(f"    Nodes: {list(G.nodes())}")
    print(f"    Edges: {list(G.edges(data=True))}")
    assert G.number_of_nodes() == 3
    assert G.number_of_edges() == 2

    # --------------------------------------------------
    # BUS EMBEDDING
    # --------------------------------------------------

    print("\n[19] Bus.set_embedding()")
    b1.set_embedding([0.1, 0.2, 0.3])
    print(f"    b1.embed = {b1.embed}")
    assert b1.embed.shape == (3,)

