# ==========================================================
# POWER TRANSFER DISTRIBUTION FACTOR (PTDF)
#
# Computes the linear sensitivity of edge flows to
# node injections in a weighted network:
#
#     Δf = PTDF · Δp
#
# where
#
#     Δp = nodal injection change
#     Δf = resulting edge flow change
#
# PTDF is derived from:
#
#     PTDF = W Aᵀ L⁺
#
# where
#
#     A  = incidence matrix
#     W  = edge weight matrix
#     L  = weighted Laplacian
#     L⁺ = Moore-Penrose inverse of L
#
# Interpretation:
#
#     PTDF[e,i]
#
# gives the change in flow on edge e caused by
# a unit injection at node i balanced by the
# network reference.
#
# This is the graph-theoretic analogue of the
# DC power-flow PTDF matrix used in power systems.
# ==========================================================

import numpy as np


class PTDFCalculator:

    def __init__(self, case):

        self.case = case

        self.ptdf = None

    def build(self):

        Bbus = self.case.build_bbus_dc()

        n = Bbus.shape[0]

        slack = self.case.slack_bus()

        slack_idx = slack.idx

        keep = [
            i
            for i in range(n)
            if i != slack_idx
        ]

        Bred = Bbus[
            np.ix_(keep, keep)
        ]

        Binv = np.linalg.inv(Bred)

        m = self.case.branch_count()

        PTDF = np.zeros((m, n))

        branches = list(
            self.case.branches.values()
        )

        for k, branch in enumerate(branches):

            ii = self.case.buses[branch.from_bus].idx
            jj = self.case.buses[branch.to_bus].idx

            row = np.zeros(n)

            row[ii] = 1.0 / branch.x
            row[jj] = -1.0 / branch.x

            row_red = row[keep]

            PTDF[k, keep] = row_red @ Binv

        self.ptdf = PTDF

        return PTDF