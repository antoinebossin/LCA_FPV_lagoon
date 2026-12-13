#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests_estimation.py — batterie de tests de estimation_productible_onsite.py

Lancer :  python tests_estimation.py
Couvre :
  - tests UNITAIRES sur données synthétiques (intégration irradiance,
    reconstruction parc complet, régression, bilan annuel, encrassement/PR,
    lien mensuel) — vérifient la JUSTESSE des calculs ;
  - tests d'INTÉGRITÉ + smoke test sur les vraies données en cache (carte,
    cache_inv_daily, sorties) — vérifient la COHÉRENCE du pipeline réel.

Aucune dépendance hors numpy/pandas (+ le module testé). Sort un code != 0 si un
test échoue (utilisable en CI).
"""
import os
import sys
import json
import tempfile
import traceback

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import estimation_productible_onsite as M  # noqa: E402

# ---------------------------------------------------------------------------
#  Mini-framework
# ---------------------------------------------------------------------------
_PASS, _FAIL = 0, 0


def check(cond, msg):
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print("   ✓ %s" % msg)
    else:
        _FAIL += 1
        print("   ✗ ÉCHEC : %s" % msg)


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


# ---------------------------------------------------------------------------
#  1. Intégration de l'irradiance (W/m² 1 min -> kWh/m²/jour)
# ---------------------------------------------------------------------------
def test_integration_irradiance():
    print("\n[1] Intégration irradiance (.dat TOA5 -> kWh/m²/jour)")
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "FSU1"))
        path = os.path.join(d, "FSU1", "FSU1_0.dat")
        lines = ['"TOA5","CR6","CR6","1","x","y","1","T"',
                 '"TIMESTAMP","RECORD","Cell1Irradiance"',
                 '"TS","RN","W/m2"',
                 '"","",""']
        # 720 minutes de jour (06:00->17:59) à 500 W/m² => 6 kWh/m² ; nuit à 0
        rec = 0
        for h in range(24):
            for mn in range(60):
                val = 500 if 6 <= h < 18 else 0
                lines.append('"2025-11-01 %02d:%02d:00",%d,%d' % (h, mn, rec, val))
                rec += 1
        open(path, "w").write("\n".join(lines) + "\n")

        out = M.irradiance_journaliere(d, ["FSU1/FSU1_*.dat"], "Cell1Irradiance",
                                       "TEST", 0, 540, None)
        check(len(out) == 1, "un seul jour retourné")
        check(approx(out["ghi_kWh_m2"].iloc[0], 6.0, tol=1e-9),
              "intégration = 6,00 kWh/m² (720 min × 500 W/m²) -> %.4f"
              % out["ghi_kWh_m2"].iloc[0])
        check(int(out["n_min_jour"].iloc[0]) == 720, "720 minutes de jour comptées")

        # un jour mal couvert (100 min) doit être rejeté
        path2 = os.path.join(d, "FSU1", "FSU1_1.dat")
        l2 = lines[:4]
        for mn in range(100):
            l2.append('"2025-11-02 12:%02d:00",%d,500' % (mn % 60, mn))
        open(path2, "w").write("\n".join(l2) + "\n")
        out2 = M.irradiance_journaliere(d, ["FSU1/FSU1_*.dat"], "Cell1Irradiance",
                                        "TEST", 0, 540, None)
        check(set(out2["date"].dt.strftime("%Y-%m-%d")) == {"2025-11-01"},
              "jour mal couvert (100 min < 540) rejeté")

    # décalage horaire : l'énergie TOTALE doit être conservée (test isolé, sans
    # filtre de couverture car le décalage scinde la journée sur deux dates).
    with tempfile.TemporaryDirectory() as d2:
        os.makedirs(os.path.join(d2, "FSU1"))
        p3 = os.path.join(d2, "FSU1", "FSU1_0.dat")
        L = lines[:4]                      # même en-tête TOA5
        rec = 0
        for h in range(24):
            for mn in range(60):
                val = 500 if 6 <= h < 18 else 0
                L.append('"2025-11-01 %02d:%02d:00",%d,%d' % (h, mn, rec, val))
                rec += 1
        open(p3, "w").write("\n".join(L) + "\n")
        e0 = M.irradiance_journaliere(d2, ["FSU1/FSU1_*.dat"], "Cell1Irradiance",
                                      "TEST", 0, 0, None)["ghi_kWh_m2"].sum()
        e10 = M.irradiance_journaliere(d2, ["FSU1/FSU1_*.dat"], "Cell1Irradiance",
                                       "TEST", -10, 0, None)["ghi_kWh_m2"].sum()
        check(approx(e0, 6.0, 1e-9) and approx(e10, 6.0, 1e-9),
              "énergie conservée sous décalage horaire (%.3f -> %.3f)" % (e0, e10))


# ---------------------------------------------------------------------------
#  2. Reconstruction parc complet (remplacement par voisins)
# ---------------------------------------------------------------------------
def test_parc_complet():
    print("\n[2] Reconstruction parc complet")
    carte = pd.DataFrame({
        "device_sn": ["A", "B", "C", "D"],
        "plateforme": ["1", "1", "2", "2"],
        "orientation": ["", "", "", ""],
    })
    # jour 1 : tous présents ; jour 2 : B absent (plateforme 1), D=0 (plateforme 2)
    inv = pd.DataFrame({
        "sn": ["A", "B", "C", "D", "A", "C", "D"],
        "date": pd.to_datetime(["2025-11-01"] * 4 + ["2025-11-02"] * 3),
        "kWh": [10.0, 12.0, 8.0, 6.0,  10.0, 8.0, 0.0],
    })
    plant = M.reconstruire_parc_complet(inv, carte)
    j1 = plant.loc[plant["date"] == "2025-11-01", "prod_kWh"].iloc[0]
    j2 = plant.loc[plant["date"] == "2025-11-02", "prod_kWh"].iloc[0]
    # jour 1 = 10+12+8+6 = 36
    check(approx(j1, 36.0), "jour complet = somme brute (36) -> %.1f" % j1)
    # jour 2 : A=10 ; B absent -> moyenne plateforme1 reportant = A = 10 ;
    #          C=8 ; D=0 -> moyenne plateforme2 reportant = C = 8 ; total = 36
    check(approx(j2, 36.0),
          "jour avec B absent et D=0 reconstruits par voisins (36) -> %.1f" % j2)
    check(int(plant.loc[plant["date"] == "2025-11-02", "n_rep"].iloc[0]) == 2,
          "n_rep = 2 le jour 2 (A et C seulement)")


# ---------------------------------------------------------------------------
#  3. Régression journalière
# ---------------------------------------------------------------------------
def test_regression():
    print("\n[3] Régression productible <-> irradiance")
    irr = np.linspace(1, 6, 40)
    prod = 20.0 * irr            # parfaitement proportionnel, pente 20
    plant = pd.DataFrame({"date": pd.date_range("2025-11-01", periods=40),
                          "prod_kWh": prod})
    irrd = pd.DataFrame({"date": pd.date_range("2025-11-01", periods=40),
                         "ghi_kWh_m2": irr})
    diag, j = M.regression(plant, irrd, "T")
    check(diag is not None and approx(diag["k_origine"], 20.0, tol=1e-3),
          "pente origine ≈ 20 -> %.3f" % diag["k_origine"])
    check(approx(diag["r2"], 1.0, tol=1e-6), "R² ≈ 1 sur données parfaites")
    check(diag["n_jours"] == 40, "40 jours appariés")


# ---------------------------------------------------------------------------
#  4. Bilan annuel (complétion des mois manquants / peu couverts)
# ---------------------------------------------------------------------------
def test_bilan_annuel():
    print("\n[4] Bilan annuel")
    # productible mesuré seulement pour 2 mois bien couverts (jan, fév)
    prod_monthly = pd.DataFrame({
        "ym": ["2026-01", "2026-02", "2025-10"],
        "month": [1, 2, 10],
        "prod_kWh": [3000.0, 3200.0, 50.0],
        "n_jours": [31, 28, 1],
        "days_in_month": [31, 28, 31],
        "coverage": [1.0, 1.0, 0.03],
    })
    irr_monthly = pd.DataFrame({"month": list(range(1, 13)),
                                "ghi_jour": [4.0] * 12,
                                "ghi_kWh_m2": [120.0] * 12})
    bil = M.bilan_annuel(prod_monthly, irr_monthly, k=25.0, months_to_extend=[])
    src = dict(zip(bil["month"], bil["source"]))
    check(src[1] == "reel" and src[2] == "reel", "jan/fév = réel")
    check(src[10] == "estime_irr", "octobre (couverture 3%) basculé en estimé")
    check(approx(float(bil.loc[bil["month"] == 6, "prod_retenu"].iloc[0]),
                 25.0 * 120.0), "mois manquant = k×irradiance (3000)")


# ---------------------------------------------------------------------------
#  5. Encrassement FSU1 vs WS + Performance Ratio
# ---------------------------------------------------------------------------
def test_comparer_ws_fsu1():
    print("\n[5] Encrassement FSU1/WS + PR")
    dates = pd.date_range("2025-04-01", periods=30)
    ws = pd.DataFrame({"date": dates, "ghi_kWh_m2": np.full(30, 5.0)})
    f1 = pd.DataFrame({"date": dates, "ghi_kWh_m2": np.full(30, 4.0)})  # 0,8×WS
    irr_monthly = pd.DataFrame({"month": list(range(1, 13)),
                                "ghi_jour": [4.0] * 12,
                                "ghi_kWh_m2": [120.0] * 12})  # GHI_an FSU1 = 1440
    comp = M.comparer_WS_FSU1(f1, ws, irr_monthly, prod_annuel=40000.0, kWc=40.0)
    check(approx(comp["ratio_FSU1_sur_WS"], 0.8, tol=1e-6),
          "ratio FSU1/WS = 0,80 -> %.3f" % comp["ratio_FSU1_sur_WS"])
    check(approx(comp["encrassement_pct"], 20.0, tol=1e-3), "encrassement = 20 %")
    check(approx(comp["rendement_kWh_kWc_an"], 1000, tol=1e-3),
          "rendement = 40000/40 = 1000 kWh/kWc/an")
    # PR_WS = 1000 / (1440/0.8) = 1000/1800 = 0,556 ; PR_FSU1 = 1000/1440 = 0,694
    check(approx(comp["WS"]["PR"], 0.56, tol=0.01), "PR (WS) ≈ 0,56")
    check(approx(comp["FSU1"]["PR"], 0.69, tol=0.01), "PR (FSU1) ≈ 0,69")
    check(comp["FSU1"]["PR"] > comp["WS"]["PR"],
          "PR FSU1 (encrassé) > PR WS (réaliste)")


# ---------------------------------------------------------------------------
#  6. Lien mensuel
# ---------------------------------------------------------------------------
def test_lien_mensuel():
    print("\n[6] Lien mensuel")
    prod_monthly = pd.DataFrame({
        "ym": ["2025-1%d" % i for i in (1, 2)] + ["2026-0%d" % i for i in (1, 2, 3)],
        "month": [11, 12, 1, 2, 3],
        "prod_kWh": [3000, 3300, 2900, 3600, 3100],
        "n_jours": [30, 31, 30, 28, 31],
        "coverage": [1.0, 1.0, 1.0, 1.0, 1.0],
    })
    irr_monthly = pd.DataFrame({"month": [11, 12, 1, 2, 3],
                                "ghi_jour": [4.3, 4.4, 4.1, 5.2, 4.7],
                                "ghi_kWh_m2": [129, 136, 127, 146, 146]})
    lien = M.lien_mensuel(prod_monthly, irr_monthly)
    check(lien["n_mois"] == 5, "5 mois bien couverts")
    check(0.0 <= lien["r"] <= 1.0 and lien["r"] > 0.7,
          "corrélation mensuelle forte (r=%.2f)" % lien["r"])


# ---------------------------------------------------------------------------
#  7. Intégrité des vraies données (carte + cache)
# ---------------------------------------------------------------------------
def test_integrite_donnees():
    print("\n[7] Intégrité des données réelles")
    cfg = M.CONFIG
    carte = M.charger_carte(cfg["carte_csv"])
    check(carte is not None and len(carte) == 58, "carte = 58 onduleurs")
    if carte is None:
        return
    kWc = pd.to_numeric(carte["kwp_inverter"], errors="coerce").sum()
    check(38.0 <= kWc <= 41.0, "kWc installé réaliste (%.2f kWc)" % kWc)
    cache = cfg.get("inv_daily_cache")
    if cache and os.path.exists(cache):
        inv = pd.read_csv(cache, dtype={"sn": str})
        sn_carte = set(carte["device_sn"]); sn_inv = set(inv["sn"].unique())
        check(sn_inv.issubset(sn_carte) or len(sn_inv & sn_carte) >= 55,
              "les SN du productible sont dans la carte (%d/%d)"
              % (len(sn_inv & sn_carte), len(sn_inv)))
    else:
        print("   (cache_inv_daily.csv absent : sous-test sauté)")


# ---------------------------------------------------------------------------
#  8. Smoke test end-to-end (caches présents) + plages des sorties
# ---------------------------------------------------------------------------
def test_smoke_end_to_end():
    print("\n[8] Smoke test end-to-end")
    cfg = M.CONFIG
    needed = [cfg["inv_daily_cache"], cfg.get("irr_cache_fsu1"),
              cfg.get("irr_cache_ws")]
    if not all(p and os.path.exists(p) for p in needed):
        print("   (caches manquants : on lance quand même main() pour (re)générer)")
    try:
        M.main()
        check(True, "main() s'exécute sans exception")
    except Exception as e:
        check(False, "main() a levé : %s" % e)
        traceback.print_exc()
        return
    diagp = os.path.join(cfg["out_dir"], "diagnostics.json")
    check(os.path.exists(diagp), "diagnostics.json produit")
    if os.path.exists(diagp):
        d = json.load(open(diagp, encoding="utf-8"))
        tot = d.get("productible_annuel_parc_complet_kWh", 0)
        check(35000 <= tot <= 45000,
              "productible annuel dans [35-45] MWh -> %.0f kWh" % tot)
        comp = d.get("comparaison_WS_FSU1") or {}
        if comp:
            check(0.40 <= comp["WS"]["PR"] <= 0.70,
                  "PR (WS) plausible -> %.2f" % comp["WS"]["PR"])
            check(15 <= comp["encrassement_pct"] <= 30,
                  "encrassement FSU1 plausible -> %.1f %%" % comp["encrassement_pct"])
    for png in ("01_regression_journaliere.png", "02_lien_mensuel.png",
                "03_encrassement_FSU1_WS.png", "05_productible_annuel.png"):
        check(os.path.exists(os.path.join(cfg["out_dir"], png)),
              "graphique %s produit" % png)


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("=" * 64)
    print("BATTERIE DE TESTS - estimation_productible_onsite")
    print("=" * 64)
    for t in (test_integration_irradiance, test_parc_complet, test_regression,
              test_bilan_annuel, test_comparer_ws_fsu1, test_lien_mensuel,
              test_integrite_donnees, test_smoke_end_to_end):
        try:
            t()
        except Exception as e:
            _FAIL += 1
            print("   ✗ EXCEPTION dans %s : %s" % (t.__name__, e))
            traceback.print_exc()
    print("\n" + "=" * 64)
    print("RÉSULTAT : %d réussis, %d échecs" % (_PASS, _FAIL))
    print("=" * 64)
    sys.exit(1 if _FAIL else 0)
