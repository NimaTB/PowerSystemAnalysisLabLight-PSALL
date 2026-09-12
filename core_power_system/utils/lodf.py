# ==========================================================
# Line Outage Distribution Factor (LODF)
#
# Quantifies how flows redistribute when an edge
# is removed from the network.
#
# For outage of edge m:
#
#     Δf = LODF[:,m] * f_m
#
# where
#
#     f_m = pre-outage flow on edge m
#
# LODF[e,m] gives the fraction of the lost flow on
# edge m that appears on edge e after the outage.
#
# Computation:
#
#     LODF[e,m]
#         = PTDF[e,m]
#           / (1 - PTDF[m,m])
#
# for e ≠ m
#
# and
#
#     LODF[m,m] = -1
#
# indicating complete removal of the outaged edge.
#
# Applications:
#
#     - N-1 contingency analysis
#     - network robustness studies
#     - vulnerability assessment
#     - cascading failure analysis
#     - congestion redistribution
#
# This formulation is valid for any weighted graph
# with linear edge-flow relationships.
# ==========================================================

import numpy as np

from core_power_system.utils.ptdf import (PTDFCalculator)


class LODFCalculator:

    def __init__(self, case):

        self.case = case

        self.lodf = None

    def build(self):

        ptdf = PTDFCalculator(self.case).build()

        m = ptdf.shape[0]

        lodf = np.zeros((m, m))

        #
        # branch-to-branch PTDF
        #

        H = np.zeros((m, m))

        branches = list(
            self.case.branches.values()
        )

        for k, branch in enumerate(branches):

            i = self.case.buses[branch.from_bus].idx
            j = self.case.buses[branch.to_bus].idx

            H[:, k] = (ptdf[:, i]-ptdf[:, j])

        for outage in range(m):

            denom = (1.0-H[outage, outage])

            if abs(denom) < 1e-8:

                continue

            lodf[:, outage] = (H[:, outage]/ denom)

            lodf[outage, outage] = -1.0

        self.lodf = lodf

        return lodf