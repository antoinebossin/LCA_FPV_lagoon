# Specific yield reconstruction (Appendix S1)

These scripts derive the first-year specific yield of the Raʻiātea array from
its field telemetry. Their result, 1 096 kWh kWp⁻¹ yr⁻¹ at full availability,
is the value written in `acv_lagon/parametres.py`
(`PRODUCTIBLE_P0_PLEINE_DISPO`); the model then applies 97 % availability and
0.35 %/yr linear degradation (mean over 30 years: 1 009.2 kWh kWp⁻¹ yr⁻¹).

| Script | Role |
|---|---|
| `estimation_productible_onsite.py` | Reference pipeline: daily energy per micro-inverter from the Solarman exports, full-array reconstruction (an inverter missing or stopped on a given day is replaced by the mean of its neighbours on the same platform), coupling with on-site irradiance (stations FSU1 and WS), completion of the missing months. |
| `productible_corrige.py` | Replays the reference pipeline with the five corrections of Appendix S1 (telemetry truncation, days without data, site-wide outages, prolonged outage of one platform, chronically low inverters), each switchable (`--sans N`) and quantified. |
| `couverture_telemetrie.py` | Fraction of each day actually covered by the telemetry, used by correction 1. |
| `diagnostic_parc.py` | Per-inverter performance diagnostic over the healthy window. |
| `tests_estimation.py` | Consistency tests of the reference pipeline. |

## Input data (not distributed)

The scripts read, relative to their own folder:

- hourly Solarman exports of the 38 micro-inverters (August 2025 – May 2026);
- the inverter map (serial number, platform, installed kWp, failure dates);
- the raw files (Campbell TOA5) of the on-site stations FSU1, FSU2 and WS.

These data, and the daily aggregates derived from them, are held by CNRS and
are available from the corresponding author on reasonable request. The paths
are set in the `CONFIG` dictionary at the top of
`estimation_productible_onsite.py`.

Comments and console messages are in French.
