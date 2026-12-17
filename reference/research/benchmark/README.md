# Synthetic signed current samples

Review the [acquisition model](../../../docs/RESEARCH.md#signed-raw-cycles). Each trace has 64 prescribed measurements. The integer table in sparse.txt gives row, phase and coefficient scaled by 10¹⁰. Run `python sparse_check.py` in this directory to check the bounded-error rule. Run `python -m lab.research cycles` at the repository root to apply it to both traces. Assumptions are conditional. There is no laboratory calibration or device power result here.
