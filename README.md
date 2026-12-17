# Isotherm

Isotherm is a local workbench for reviewing low-temperature electron transport scans. It checks the calibration record, estimates electrical power under a fixed model, and shows which measurements could change the conclusion.

Try an example where two devices give the same calibration trace while their modeled power gains have opposite signs. The workbench withholds a decision until electron temperature can be established independently.

**Scope** · Research software, version 0.2.0. Browser examples are synthetic. No laboratory device has been validated. Shared deployments are disabled. All processing stays on the local workstation.

## Run locally

Tested on Linux x86-64 with CPython 3.12.16. Use a fresh environment with the pinned dependencies. No external account, hardware connection, or JavaScript build is needed.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m lab serve
```

Open [127.0.0.1:8765](http://127.0.0.1:8765/). A fresh session opens an isolated synthetic project. See [local operations](docs/OPERATIONS.md) to reopen a project or issue a reviewer ticket. Never expose this service to a network.

To install offline, first prepare a directory of approved wheels for your target system. On a matching connected staging machine, use `python -m pip download --only-binary=:all: -r requirements.lock -d wheelhouse`. Verify the packages through your own trusted distribution process and transfer them to the workstation. In the activated environment install with `python -m pip install --no-index --find-links wheelhouse -r requirements.lock`. This repository contains source and synthetic fixtures. Python and third-party wheels are separate prerequisites.

## Reproduce an analysis

With the virtual environment active, run these commands from the project root. Use a new output directory for each retained run.

```sh
python -m lab test
python -m lab replay --case clean --out ../isotherm-clean
python -m lab verify ../isotherm-clean
python -m lab replay --case clean --zip ../isotherm-example.zip
python -m lab verify ../isotherm-example.zip
python -m lab replay --case deceptive
python -m lab replay --case equal-scan
python tools/validate_examples.py ../isotherm-examples
```

The verifier accepts the ZIP from **Export evidence** directly. It stages only recognized files in a private temporary directory. For a reviewer handoff, use `--fingerprint` with a public-key SHA-256 from a separately trusted channel.

Every saved example includes a two-page PDF, JSON result, run specification, review trail, relevant source files and a signed manifest. The verifier recalculates the result with the installed code. A valid signature from an included key establishes consistency. Independent authentication of the signer requires an externally trusted fingerprint. Use only a trusted matching checkout for verification.

| Synthetic example | Result to check |
| --- | --- |
| `clean` | Replay +4.0606%, direct simulation +4.0673%. Treating observed width as intrinsic gives −9.5549%. |
| `deceptive` | A necessary thermal-slope constraint fails at CSV line 602. No solver run. |
| `ambiguous`, `equal-scan` | Missing thermometry blocks inference. Two compatible models give +4.0673% and −6.5394%. |
| `asymmetric-a`, `asymmetric-b` | Swapping the two transport directions changes the result. |
| `voltage-002`, `voltage-003` | Increasing the grouped routing error from 0.002 to 0.003 makes the interval cross zero. |
| `harmonic`, `flat`, `conflict` | Separate signed harmonic checks distinguish a compatible response, insufficient information and an inconsistent trace. |
| `cycles` | The first transport moment has opposite signs in two synthetic current traces. This result alone cannot determine delivered power. |
| `controls` | Deliberately perturbed sweeps expose lag, heating, shape drift and bias dependence. |

The reference scan assumes 8 mK calibration, 16 and 32 mK reservoirs, a single external spin-resolved mode per lead and fixed normalized bias 1.28. The assumed heat-loss model can reverse the result. Reported sensitivities have no statistical confidence level. Local convergence cannot establish global uniqueness.

## What could reverse the clean result?

The reference fit assumes a heat-loss coefficient for both floating islands. With the same scan and a coefficient 2.5 times larger, the central power gain moves from **+4.061% to −0.654%**. Rebalancing the two islands under input perturbations gives −1.674% to +0.368% in the latter case. The correct conclusion across those assumptions is **inconclusive**. Measure both islands’ heat losses and electron temperatures under load, then compare against independently measured current.

The workbench, CLI, standalone viewer and PDF distinguish this sensitivity from the fixed-model result. See [the calculation and diagnostic table](docs/PHYSICS.md#island-heat-loss-sensitivity).

## Version compatibility

A report is tied to the source and runtime that created it. Verify earlier public examples using the [0.1.0 source snapshot](https://github.com/blakestone-x/isotherm/tree/57583b2bd2522586c0441781483a349fcd40d129) and the original environment. Use a fresh directory for new runs. Keep old observations, receipts and reviews intact.

## Methods and review

- [Intake contract](docs/INTAKE.md), [fixed thermal model](docs/PHYSICS.md) and [separate diagnostics](docs/RESEARCH.md)
- [Blinded prediction, witness and reveal protocol](docs/PILOT.md) and [restricted measurement audit](docs/MEASURED.md)
- [Threat model](docs/THREAT-MODEL.md), [operations](docs/OPERATIONS.md) and [OpenAPI schema](docs/openapi.json)

Keep all observations, calibration evidence, private keys, exports and reviewer notes outside the repository. The optional acquisition audit withholds physical device approval. No instrument control, accredited calibration or independent human scientific endorsement is provided.

## Developer checks

`python tools/build_demo.py` generates a self-contained, read-only seven-case viewer in the parent directory. `python web/client_smoke.py` uses Node 22+ and a document adapter to exercise the client against a local API. It does not test browser layout. Run `python tools/benchmark.py` on Linux to measure ingestion and computation separately. The complete numeric tests require Python assertions enabled.

Isotherm incorporates selected Transport-Lab and calibration model code and synthetic fixtures. AI assisted with implementation, analysis, documentation and tests. This public source snapshot excludes unpublished manuscripts, original archives, operational logs, signing keys and development history. No additional software license is granted in this release.
