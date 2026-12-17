# Fixed thermal replay

This engine answers one conditional question. For a synthetic one-mode filter scanned at 8 mK, do the computed power and the nonlinear input-error refits under the same heat law fall on the same side of the matched elastic reference? It gives no device approval, efficiency claim, statistical confidence level or certified power enclosure. The model borrows an island heat law from a different device.

## Evidence boundary

Use the versioned import workflow before invoking the numerical function. The importer checks the metadata, zero excitation, calibrated axis, ordering, masks, coverage, uniform grid, calibration dates, temperature evidence and a necessary thermal shape inequality. The lower-level solver takes an already validated, increasing array in microelectronvolts with two normalized conductance columns. It cannot authenticate a calibration record. Its optional direction describes the acquisition before any audited reversal.

An 8 mK thermal scan can have the same shape as a different filter at a different electron temperature. The displayed logistic fit fixes the temperature at the supplied value. Neither a small fit residual nor the necessary slope test proves the temperature, an unchanged spectrum under load, or the absence of lock-in broadening. An unverified electron temperature requires abstention.

The fixed model follows the Transport-Lab engineering calculation. The frozen replay.py and feasibility.py in reference/engineering are regression references. The production solver implements the balance law separately and uses NumPy and SciPy. AI assistance was used for implementation, tests and documentation. No independent human scientific signoff has occurred.

## Reference convention

- Temperatures are relative to the 16 mK cold bath. The hot reservoir is 32 mK, the scan temperature ratio is 0.5 and the bias is 1.28 in units of \(k_B T_C\).
- \(x=E/(k_B T_C)-2v\). Zero is the Fermi crossing. One unit is 1.37877332194 µeV. Offsets span at least ±40 units. All terminal energies in the electronic ledger use the unshifted hot-potential zero unless marked shifted.
- Each electrical lead has one spin-resolved external mode. Two additional equilibrated, floating contacts A and B have one mode each. The two directional curves t and r carry C,B toward H,A and H,A toward C,B respectively. They need not sum to one.
- Power and heat are in units of \(P_0=k_B^2 T_C^2/h\), approximately 73.64623 aW. The matched ceiling is \(0.316346711370206 k_B^2 (T_H-T_C)^2/h\), or 23.29774 aW here. Charge current units are \(e k_B T_C/h\). Positive current leaves a terminal.
- A and B independently lose heat to the cold bath by \(L_i=2.752\times 10^{-8}(T_i^{5.709}-T_C^{5.709})\) watts for temperatures in kelvin. This assumption is a major unresolved error source. Other heat paths, probe loading, drive work and interactions are absent by construction.

## From rows to power

Write \(m_i=\mu_i/(k_B T_C)-2v\), \(s_i=T_i/T_C\), and \(M_i=(m_i,m_i^2/2+\pi^2s_i^2/6)\). H and C have fixed states \((-2v,2)\) and \((-v,1)\). Let \(f_i(z)=[1+\exp((z-m_i)/s_i)]^{-1}\). For a pair of states form the vector kernel

\[
K_{ij}(x)=\frac{1}{\pi\theta}\int_0^{\pi\theta}
\Re\left[(1,x+iy)\left(f_i(x+iy)-f_j(x+iy)\right)\right]dy .
\]

The projected moments are \(D_t=\int G_t K_{BC}\,dx\) and \(D_r=\int G_r K_{HA}\,dx\). Only the Fermi functions use complex arguments. The preflighted conductance values are linearly interpolated on the real axis. All raw rows remain unchanged.

The electronic number and shifted-energy pairs, in H,A,C,B order, are

\[
M_H-M_B+D_t,\quad M_A-M_C-D_t,\quad
M_C-M_A-D_r,\quad M_B-M_H+D_r .
\]

For A and B, set number current to zero and add \(L_i/P_0\) to the energy component before setting it to zero. Work is \(v I_H\), hot electronic heat is \(X_H+2v I_H\) and cold electronic heat is \(X_C+v I_C\). The ledger records particle balance, total electronic energy, both losses, heat closure and entropy production. Total hot heat in an actual experiment requires separate evidence about all thermal paths.

Each report includes a map from display points to original CSV lines and the 12 largest two-channel local power derivative norms, holding offsets fixed. The calculation applies the transpose of the interpolation operator to the fitted-state quadrature gradient. The active row count refers to interpolation neighbors on the primary grid. On very dense scans only a subset of rows contributes directly to that grid. All rows pass through intake. An alternate grid probes discretization error. Neither grid excludes unresolved features between nodes.

## Numerical acceptance

| Check | Policy |
| --- | --- |
| Primary | 32 Gauss nodes per unit on [−40,40], 24 Gauss nodes on the vertical half-strip |
| Cross-check | Composite Simpson integration at 0.025 thermal units and 64 vertical midpoints |
| Starts | Three recorded initial states, analytic Jacobian and bounded least squares. Keep every candidate |
| Domain | Fitted temperatures in [1,2] and absolute shifted potentials at most 4 |
| Balance | Maximum absolute probe residual at most 10⁻⁹ and ledger closure within 10⁻⁸ |
| Jacobian | 2-norm condition number at most 10⁸. Centered differences at step 10⁻⁵ agree within 10⁻⁷ |
| Agreement | State spread between starts at most 10⁻⁶. Cross-grid power, heat, fractional gain and state differences at most 10⁻⁴ |
| Decision | Abstain on failed checks, incompatible starts, failed refits, signs spanning zero or normalized power within 10⁻⁴ of the ceiling |

All tolerances are deterministic engineering choices. The two grids share equations and arithmetic. The direct synthetic comparator instead integrates the original four-by-four scattering matrix. No search here proves global uniqueness. A display-only step overlay estimates the two logistic widths and centers with a fixed thermal kernel. For nearly exact symmetric step data, a supplemental calculation contrasts fitted and naive widths using direct real-axis Simpson integration on [−80,80] with step 0.01. The overlay never supplies the replayed power.

## Error propagation

The intake budget augments the declared uniform sample error by \(\Delta^2/(24\sqrt3\,\theta^2)\), using the largest normalized spacing. Fixed-state moment allowances add a number and energy tail vector \(8e^{-18}(1,42+\pi\theta)\) per channel. These allowances alone cannot establish a bound on refitted work.

For the four balance equations \(F(y,D)\) let \(J\) be their full state Jacobian and \(P_y\) the full state gradient of work at fixed scan. Local sensitivity to independent moment perturbations is

\[
P_D-P_y J^{-1}\operatorname{diag}(-1,-1,1,1).
\]

The code projects this derivative back to both conductance curves. It takes opposing sign patterns on the quadrature nodes at the declared error and again at sample plus interpolation error with signed tail perturbations. It solves all four balances again for each case. These are relaxed stress directions. They may extend beyond a realizable transmission, and the calculation does not clip them. The reported span includes accepted primary starts, the alternate grid and four refits. It is a sensitivity range without statistical coverage or guaranteed enclosure. Nonlinear extrema, calibration mistakes and physical model errors may exceed it. No directed-rounding guarantee is asserted for this solver.

## Island heat-loss sensitivity

A supported reference replay also records a separate `leakage_sensitivity` calculation. Each case multiplies the coefficient of the assumed heat law for both islands by the same factor. The scan, bath temperatures, bias and exponent remain fixed. The solver rebalances both floating potentials and temperatures, so the actual lost heat need not scale linearly with the multiplier. The three factors are illustrative. They have no assigned probabilities, and their endpoints do not bound an actual device.

The 1× row reuses the parent fit, candidate list, numerical checks and input-error refits. At 0.5× and 2.5× the solver repeats all three starts, the independent quadrature, Jacobian and conservation checks, and the four nonlinear input perturbations **with the changed coefficient**. The JSON preserves all trial states. Temperatures are in mK in A,B order. Each `delta_gain_pp` is a percentage-point change from the parent gain. These extra cases leave the fixed-law decision and its input sensitivity span unchanged. To omit the comparison in a direct library call, pass `include_leakage_sensitivity=False` to `analyze`. Inconclusive reference runs skip the comparison.

| Assumed coefficient | Island A, mK | Island B, mK | Clean central gain | Input refits and grid checks | Direction compared with reference |
| ---: | ---: | ---: | ---: | ---: | --- |
| 0.5× | 18.490 | 28.775 | +6.310% | +5.269% to +7.352% | Above |
| 1× | 18.097 | 28.026 | +4.061% | +3.027% to +5.096% | Above |
| 2.5× | 17.382 | 26.551 | −0.654% | −1.674% to +0.368% | Inconclusive |

The 2.5× central estimate changes sign. Its refits still allow both directions. `accepted` refers only to numerical checks. A rejected alternative retains its candidates and has null summary estimates. `sign_reversal` reports whether sampled central estimates lie on opposite sides of the numerical decision margin. It is null if no reversal was found and any case failed or was too close to the margin. The group `direction` is inconclusive when any case is unresolved or the cases disagree. Neither a reversal nor agreement certifies a device decision or bounds behavior between sampled coefficients. The next test is an independent measurement of island temperatures, heat losses and load current under bias.

## Reproduction and what changes the decision

Run `python -B -m unittest -v tests.test_physics` from the release root after installing the pinned dependencies. Tests use the synthetic fixtures under fixtures/ and the original matrix solver. Single-threaded BLAS is recommended.

| Test | Computed result | Meaning |
| --- | --- | --- |
| 0.30 µeV symmetric step | Direct +4.06728%, replay +4.06056%, naive −9.55490% | Thermal broadening alone reverses the naive width-based decision |
| Asymmetric centers 0.5 and 1.1 | Replay +2.45690% | Direct power and heat agree within 0.0001 normalized units |
| Reversed centers 1.1 and 0.5 | Replay +3.15118% | Exchanging t and r changes the result |
| 0.50 µeV synthetic step | Nominal −0.231%, refits approximately −1.258% to +0.798% | Inconclusive |
| Assumed heat-loss coefficient multiplied by 2.5 | Clean central gain falls from +4.061% to −0.654% | The direction remains unresolved under input errors |

For the clean fixture the input sensitivities span approximately +3.027% to +5.096% under the assumed law. The independent next experiment should measure electron temperature and island heat loss on the same device, check both sweep directions, repeat at operating bias and compare the preregistered current with a withheld terminal measurement. A positive synthetic result alone supplies no basis to approve a device.
