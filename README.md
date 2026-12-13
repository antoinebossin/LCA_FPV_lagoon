# LCA_FPV_lagoon — life cycle assessment of a floating PV demonstrator on a coral lagoon

Parameterised, cradle-to-grave life cycle assessment model of the floating
photovoltaic (FPV) demonstrator installed in the lagoon of Raʻiātea, French
Polynesia (four experimental platforms: SH81, SH51, SH81-UV, SH51-UV).

This repository reproduces the results of the article:

> A. Bossin, A. Cue Gonzalez, M. Marchand-Lasserre, E. Drahi, S. Planes, M. Adgé.
> *Beyond the carbon footprint: the first life cycle assessment of a floating
> photovoltaic demonstrator on a coral lagoon.* Submitted to Sustainable Energy
> Technologies and Assessments (2026).

Functional unit: 1 kWh of net electricity delivered to the Raʻiātea grid.
Impact assessment: EF v3.1 (16 midpoint categories) and ReCiPe 2016 v1.03
endpoint (H). Background database: ecoinvent 3.11 cut-off.

---

## Contents

```
├── ACV_main.ipynb          main notebook, executed (outputs of the run used in the article)
├── acv_lagon/              the LCA model (29 Python modules)
├── yield_reconstruction/   scripts behind the specific yield (Appendix S1)
├── requirements.txt
├── CITATION.cff
└── LICENSE                 Apache License 2.0
```

Code comments and console messages are in French; function names, figure
labels and exported tables are in English.

### `acv_lagon/` — the model

Built on [brightway2](https://github.com/brightway-lca/brightway2) and
[lca_algebraic](https://github.com/oie-mines-paristech/lca_algebraic); the
photovoltaic manufacturing inventory reuses the parameterised bricks of
`parasol_lca` (Besseau et al., 2023). One file per inventory item:

| Module | Role |
|---|---|
| `config.py`, `projet.py`, `ecoinvent.py` | databases, impact methods, Brightway project, background datasets |
| `parametres.py`, `modalites.py` | all model parameters (with units and distributions) and the field data of the four platforms |
| `parasol_bridge.py`, `panneaux.py`, `onduleurs.py` | PV modules (from parasol_lca), micro-inverters and module wiring |
| `structure.py`, `ancrage.py`, `cable.py` | aluminium/stainless structure and floats, mooring, shore connection cable (3D bathymetric length) |
| `maintenance.py`, `repeteurs.py`, `transport.py`, `chantier.py`, `electricite.py` | cleaning, Wi-Fi repeaters, freight, installation and decommissioning, island grid mix |
| `fin_de_vie.py` | end of life: landfill (baseline), export recycling (cut-off / closed loop), float incineration variants |
| `systeme.py` | assembly of the full system and impact calculation per kWh |
| `incertitude.py`, `sensibilite.py` | Monte Carlo propagation, Sobol indices (SALib), paired comparisons |
| `resultats.py`, `endpoint.py`, `territoire.py`, `litterature.py`, `economie.py` | result tables and figures, ReCiPe endpoint, transposition to 54 islands, harmonised literature benchmark, CAPEX and LCOE |
| `checks.py`, `tests.py` | consistency checks (34 tests, run at the end of the notebook) |
| `brancher_chantier.py` | one-off patch kept for traceability; not used by the notebook |

The data of the 54 islands, the published values of the literature benchmark
and the cost data are written in the modules themselves (`territoire.py`,
`litterature.py`, `economie.py`), so the notebook needs no external input file
besides the Brightway project.

---

## Requirements

- Python 3.11 (brightway2 fails on older kernels with *unsupported pickle protocol: 5*);
- the packages of `requirements.txt`;
- a Brightway project containing **ecoinvent 3.11 cut-off**, the **EF v3.1**
  methods and **ReCiPe 2016 v1.03 endpoint (H)**.

ecoinvent is licensed and cannot be redistributed. The activities used are
listed in the Supporting Information of the article, so that any licence holder
can rebuild the model.

## Running

Open `ACV_main.ipynb` and run the cells in order. The notebook locates
`acv_lagon/` by itself. A full run takes about thirty minutes, dominated by the
Monte Carlo propagation (500 000 draws per configuration) and the transposition
to the 54 islands; expensive cells carry a warning.

| Notebook section | Article |
|---|---|
| 1–3 Initialisation, model, the four configurations | § 2.1–2.3, Tables 1 and 2 |
| 4 Main result, degradation, availability, lifetime | § 3.2, Table 6 |
| 5 Contribution by item, sixteen categories | § 3.1–3.2, Table 4, Figures 4 and 7 |
| 6 Uncertainty and sensitivity (Monte Carlo, Sobol) | § 2.6, Figure 6, Appendix S3 |
| 7 End of life | § 2.5 and § 3.5, Tables 3 and 5, Figure 11, Appendix S4 |
| 8 Aluminium origin and anodising | § 3.2 and § 4.1 |
| 9 Shore cable per metre laid | § 4 |
| 10 ReCiPe 2016 (H) endpoint | § 3.1, Figure 5 |
| 11 Avoided CO₂ and carbon payback | § 3.4, Table 9 |
| 12 Transposition to the 54 islands, NASA POWER cross-check | § 2.8, Figures 9 and 10, Appendix S2 |
| 13 Harmonised literature benchmark | § 2.9 and § 4.1, Table 7, Figure 8 |
| 14 CAPEX and LCOE | § 2.7 and § 3.3, Table 8 |
| 15 Consistency checks | — |
| 16 Figure export | — |

## Specific yield (`yield_reconstruction/`)

The first-year specific yield used by the model (1 096 kWh kWp⁻¹ yr⁻¹ at full
availability, `acv_lagon/parametres.py`) comes from the field telemetry of the
demonstrator, reconstructed and corrected as described in Appendix S1. The
scripts are provided; the telemetry they read is not (see below and
`yield_reconstruction/README.md`).

## Data availability

- Life cycle inventory: Supporting Information of the article.
- Raw production telemetry, daily production aggregates and on-site irradiance
  measurements: held by CNRS, available from the corresponding author on
  reasonable request.
- ecoinvent 3.11: licensed, not redistributed.

## How to cite

Please cite the article above and this software archive:
https://doi.org/10.5281/zenodo.23227896 (all versions; each release has its own
version DOI). Citation metadata are in `CITATION.cff`.

## Licence

Apache License 2.0 — see `LICENSE`.

Contact: Antoine Bossin, antoine.bossin@etu.minesparis.psl.eu
