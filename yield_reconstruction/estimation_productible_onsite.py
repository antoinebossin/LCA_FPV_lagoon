#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
estimation_productible_onsite.py
================================
NOUVELLE VERSION (juin 2026) de l'estimation du productible de la centrale PV
flottante de Raiatea, en utilisant l'IRRADIANCE MESUREE SUR SITE au lieu de la
station Meteo-France de Tahiti.

Difference avec estimation_productible.py :
  - Avant : pas de recouvrement irradiance / productible -> on "prolongeait" le
    productible en suivant les variations d'un profil saisonnier exterieur
    (Meteo-France FAAA corrige).
  - Maintenant : la station sur site FSU1 (cellule de reference Cell1Irradiance)
    couvre jan 2025 -> juin 2026, donc TOUT le productible Solarman
    (oct 2025 -> mai 2026). On fait donc une VRAIE REGRESSION DIRECTE au pas
    JOURNALIER (beaucoup de points), bien plus robuste, puis on agrege au mois.
  - Validation croisee : FSU1 (plan des modules, sur le lagon) est comparee a la
    station meteo WS (pyranometre global horizontal, a terre ~500 m) sur leurs
    jours communs, pour confirmer la coherence de l'irradiance sur site.

Sources d'irradiance sur site (TOA5 Campbell CR6, 1 mesure/min) :
  - FSU1 : col Cell1Irradiance (W/m2), horloge correcte (heure locale).
           -> reference principale pour la regression (plan-of-array PV).
  - WS   : col IV_IRR_GLOBAL (W/m2), horloge en UTC -> decalage -10 h (Tahiti).
           On n'utilise que les enregistrements a horodatage GPS valide
           (annee >= 2024) ; la reconstruction d'horloge RECORD post-oct 2025
           (faite dans le dashboard live) n'est pas rejouee ici -> WS sert de
           validation croisee sur mars-oct 2025.

Methode :
  1. Productible journalier par onduleur (Solarman) + correction des pannes.
  2. Irradiance journaliere FSU1 et WS (integration W/m2 -> kWh/m2/jour).
  3. Regression journaliere productible = a*irr + b ET prod = k*irr (origine),
     sur les jours communs productible <-> FSU1.
  4. Validation croisee FSU1 vs WS (jours communs).
  5. Agregation mensuelle ; pour les mois calendaires sans productible mais avec
     irradiance, on complete par prod = k * irradiance_mensuelle. Bilan annuel.
  6. Sorties : CSV + graphiques.

Lancer :  python estimation_productible_onsite.py
(Les chemins sont resolus par rapport a l'emplacement du script : il tourne
quel que soit le dossier courant.)
Dependances : pandas, numpy, matplotlib.

============================================================================
 GUIDE RAPIDE - COMMENT METTRE A JOUR LES DONNEES (voir aussi DOCUMENTATION.md)
============================================================================
 1) AJOUTER DU PRODUCTIBLE (nouveaux exports Solarman) :
    - Deposer le(s) CSV dans  ACV/API_Solarman/  et ajouter le chemin dans
      CONFIG["solarman_files"] (ou adapter la liste).
    - SUPPRIMER le cache  version_actuelle/cache_inv_daily.csv  (ou mettre
      CONFIG["inv_daily_cache"]=None) pour forcer la relecture des CSV.

 2) AJOUTER DE L'IRRADIANCE (nouveaux .dat des stations) :
    - Deposer les .dat dans  ACV/donnees_mission_raiatea_capteurs/FSU1/ (ou WST/).
    - SUPPRIMER les caches  sortie_estimation_onsite/irradiance_journaliere_*.csv
      (ou mettre CONFIG["use_irr_cache"]=False) pour re-integrer l'irradiance.

 3) METTRE A JOUR L'ETAT / LA CONFIG DES ONDULEURS :
    - Editer  version_actuelle/carte_onduleurs.csv  (colonnes : device_sn,
      modalite, plateforme, num, nb_panneaux, kwp_inverter, conf, ligne_min,
      col_min, orientation, etat, panne_depuis).
    - Le kWc total (pour le Performance Ratio) = somme de la colonne
      kwp_inverter : il se met a jour automatiquement.
    - La carte peut etre regeneree depuis onduleurs_map.json (export de
      l'editeur de plan) - cf. DOCUMENTATION.md section 3.
"""

import os
import glob
import json
import calendar
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
#  Resolution des chemins : tout est resolu par rapport a l'emplacement de CE
#  fichier, donc le script tourne quel que soit le dossier depuis lequel on le
#  lance.
#    HERE = .../ACV/irradiance/version_actuelle   (script + carte + caches + sorties)
#    ACV  = .../ACV                                (donnees externes volumineuses)
# ----------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
ACV = os.path.abspath(os.path.join(HERE, "..", ".."))


def _here(*p):
    return os.path.join(HERE, *p)


def _acv(*p):
    return os.path.join(ACV, *p)


# ============================================================================
#  CONFIG
# ============================================================================
CONFIG = {
    # --- Productible (exports Solarman) ---  (gros fichiers, restes a la racine ACV)
    "solarman_files": [
        _acv("API_Solarman", "solarman_hourly_data.20250801_20251031.csv"),
        _acv("API_Solarman", "solarman_hourly_data.20251101_20251231.csv"),
        _acv("API_Solarman", "solarman_hourly_data.20260101_20260331.csv"),
        _acv("API_Solarman", "solarman_hourly_data.20260401_20260531.csv"),
    ],
    "carte_csv": _here("carte_onduleurs.csv"),
    # Cache du productible journalier par onduleur (sn,date,kWh). Si present, on
    # NE relit PAS les 9 Go de CSV Solarman. Mettre None pour forcer le re-parse.
    "inv_daily_cache": _here("cache_inv_daily.csv"),
    # Caches d'irradiance journaliere par station (ecrits puis relus).
    "irr_cache_fsu1": _here("sortie_estimation_onsite", "irradiance_journaliere_FSU1.csv"),
    "irr_cache_ws": _here("sortie_estimation_onsite", "irradiance_journaliere_WS.csv"),
    "use_irr_cache": True,   # True = relire les caches si presents

    # --- Irradiance sur site (dossiers de .dat TOA5) ---
    # Le dossier de la mission contient FSU1/, FSU2/, WST/ (WST melange WS_*,
    # FSU1_*, FSU2_*). On cible par prefixe de fichier. (reste a la racine ACV)
    "capteurs_dir": _acv("donnees_mission_raiatea_capteurs"),
    "fsu1_glob": ["FSU1/FSU1_*.dat", "WST/FSU1_*.dat"],
    "fsu1_irr_col": "Cell1Irradiance",   # cellule de reference, plan des modules
    "ws_glob": ["WST/WS_*.dat"],
    "ws_irr_col": "IV_IRR_GLOBAL",       # pyranometre global horizontal

    "ws_utc_offset_hours": -10,          # WS est en UTC -> heure locale Tahiti
    "prod_utc_offset_hours": -10,        # Solarman timestamps unix UTC -> local

    # Debut du deploiement sur le lagon : on coupe la phase de test/reglage en
    # metropole (avant ~oct 2024, irradiance quasi nulle).
    "deploiement_min_date": "2024-10-01",

    # Qualite : un jour d'irradiance n'est garde que s'il a assez de minutes
    # mesurees dans la fenetre 06h-18h (sinon integration sous-estimee).
    "min_daytime_minutes": 540,          # sur ~720 minutes de jour

    # True = productible "parc complet" (onduleur absent remplace par ses
    # voisins) -> estime le potentiel comme si tout fonctionnait. False = ancienne
    # correction de pannes (seulement les onduleurs marques 'panne' dans la carte).
    "mode_parc_complet": True,

    "out_dir": _here("sortie_estimation_onsite"),
    "months_to_extend": [],              # [] = auto (mois calendaires sans prod)
    "show_plots": False,
    "chunksize": 200_000,
}

KEY_DAILY = "Etdy_ge0"   # Daily Production(Active) kWh (reset quotidien)
KEY_SN = "SN1"           # numero de serie fiable (dans le JSON)


# ============================================================================
#  PARTIE A - PRODUCTIBLE PAR ONDULEUR (streaming)  [repris du script v1]
# ============================================================================
def _extract(raw):
    try:
        data = json.loads(raw)
    except Exception:
        return None, None
    sn = daily = None
    for it in data.get("dataList", []):
        k = it.get("key")
        if k == KEY_SN:
            sn = it.get("value")
        elif k == KEY_DAILY:
            try:
                daily = float(it.get("value"))
            except (TypeError, ValueError):
                daily = None
    return sn, daily


def _norm(name):
    return str(name).replace("﻿", "").strip().lower()


def _detecter_format(path):
    for sep in (";", ",", "\t"):
        try:
            head = pd.read_csv(path, sep=sep, nrows=0, dtype=str,
                               engine="c", encoding="utf-8-sig")
        except Exception:
            continue
        cols = list(head.columns)
        if len(cols) < 2:
            continue
        norm = {c: _norm(c) for c in cols}
        ts = next((c for c in cols if norm[c] in
                   ("timestamp", "time stamp", "ts", "time")), None)
        raw = next((c for c in cols if "raw" in norm[c] and "data" in norm[c]), None)
        if ts and raw:
            return sep, ts, raw, cols
    try:
        cols = list(pd.read_csv(path, sep=";", nrows=0, dtype=str,
                                encoding="utf-8-sig").columns)
    except Exception:
        cols = []
    return None, None, None, cols


def productible_par_onduleur(files, utc_offset_hours, chunksize):
    offset = pd.Timedelta(hours=utc_offset_hours)
    dmax = {}
    n_rows = 0
    for f in files:
        if not os.path.exists(f):
            print("   [PROD] introuvable, ignore : %s" % f)
            continue
        sep, ts_col, raw_col, cols = _detecter_format(f)
        if ts_col is None or raw_col is None:
            print("   [PROD] !! colonnes Timestamp/Raw Data introuvables dans %s"
                  % os.path.basename(f))
            continue
        print("   [PROD] lecture %s ..." % os.path.basename(f))
        reader = pd.read_csv(
            f, sep=sep, dtype=str, chunksize=chunksize,
            usecols=[ts_col, raw_col],
            on_bad_lines="skip", engine="c", quotechar='"',
            encoding="utf-8-sig")
        for chunk in reader:
            n_rows += len(chunk)
            ts = pd.to_datetime(pd.to_numeric(chunk[ts_col], errors="coerce"),
                                unit="s", errors="coerce") + offset
            ext = chunk[raw_col].apply(_extract)
            sn = ext.apply(lambda t: t[0])
            daily = ext.apply(lambda t: t[1])
            d = pd.DataFrame({"sn": sn.values,
                              "date": ts.dt.strftime("%Y-%m-%d").values,
                              "daily": pd.to_numeric(daily, errors="coerce").values})
            d = d.dropna(subset=["sn", "date"])
            for (s, dt_), v in d.groupby(["sn", "date"])["daily"].max().items():
                if pd.notna(v):
                    dmax[(s, dt_)] = max(dmax.get((s, dt_), 0.0), float(v))
            print("      ... %s lignes" % format(n_rows, ","), end="\r")
    print()
    rows = [{"sn": s, "date": pd.Timestamp(d), "kWh": v}
            for (s, d), v in dmax.items()]
    return pd.DataFrame(rows)


# ============================================================================
#  PARTIE B - CARTE ONDULEURS + CORRECTION DES PANNES  [repris du script v1]
# ============================================================================
def charger_carte(path):
    if not os.path.exists(path):
        print("   [CARTE] %s absent : aucune correction de panne." % path)
        return None
    c = pd.read_csv(path, dtype=str).fillna("")
    c["device_sn"] = c["device_sn"].str.strip()
    print("   [CARTE] %d onduleurs ; orientation=%d panne=%d"
          % (len(c), (c["orientation"] != "").sum(), (c["etat"] == "panne").sum()))
    return c


def corriger_pannes(daily_inv, carte):
    if carte is None or (carte["plateforme"] == "").all():
        plant = (daily_inv.groupby("date")["kWh"].sum().reset_index()
                          .rename(columns={"kWh": "prod_kWh"}))
        plant["corrige"] = False
        return plant
    m = carte.set_index("device_sn")
    df = daily_inv.copy()
    df["plateforme"] = df["sn"].map(m["plateforme"])
    df["orientation"] = df["sn"].map(m["orientation"])
    etat = df["sn"].map(m["etat"]).fillna("ok")
    panne_depuis = pd.to_datetime(df["sn"].map(m["panne_depuis"]), errors="coerce")
    df["en_panne"] = (etat == "panne") & (
        panne_depuis.isna() | (df["date"] >= panne_depuis))
    ok = df[~df["en_panne"]]
    grp = (ok.groupby(["date", "plateforme", "orientation"])["kWh"]
             .mean().rename("kWh_ok").reset_index())
    df = df.merge(grp, on=["date", "plateforme", "orientation"], how="left")
    df["kWh_corr"] = np.where(df["en_panne"], df["kWh_ok"].fillna(0.0), df["kWh"])
    plant = (df.groupby("date")["kWh_corr"].sum().reset_index()
               .rename(columns={"kWh_corr": "prod_kWh"}))
    plant["corrige"] = True
    print("   [CARTE] %d mesures onduleur corrigees (panne)"
          % int(df["en_panne"].sum()))
    return plant


# ============================================================================
#  PARTIE C - IRRADIANCE JOURNALIERE SUR SITE (FSU1 / WS)
# ============================================================================
def _lire_dat_irradiance(path, col):
    """Lit un .dat TOA5 -> liste (timestamp_str, valeur_W/m2) pour la colonne col.
    Renvoie [] si la colonne est absente ou le fichier illisible (TOB3 binaire)."""
    try:
        txt = open(path, encoding="latin-1").read().split("\n")
    except Exception:
        return []
    if len(txt) < 5 or not txt[0].startswith('"TOA5"'):
        return []
    hdr = txt[1].replace('"', "").split(",")
    if col not in hdr:
        return []
    ci = hdr.index(col)
    out = []
    for ln in txt[4:]:
        if not ln or ln[0] != '"':
            continue
        cs = ln.split(",")
        try:
            v = float(cs[ci])
        except (ValueError, IndexError):
            continue
        # plage physique plausible (W/m2). Rejette aberrations (-1823, etc.)
        if -10.0 <= v <= 1600.0:
            out.append((cs[0][1:20], v if v > 0 else 0.0))
    return out


def irradiance_journaliere(capteurs_dir, globs, col, station,
                           utc_offset_hours, min_daytime_minutes,
                           min_date=None):
    """Parcourt tous les .dat d'une station, integre l'irradiance (W/m2, pas
    1 min) en kWh/m2/jour (heure LOCALE). Renvoie un DataFrame
    (date, ghi_kWh_m2, n_min_jour) filtre sur les jours bien couverts."""
    files = []
    for g in globs:
        files += glob.glob(os.path.join(capteurs_dir, g))
    files = sorted(set(files))
    print("   [IRR-%s] %d fichiers, colonne %s" % (station, len(files), col))

    recs = []  # (datetime_local, wm2)
    offset = timedelta(hours=utc_offset_hours)
    n_read = 0
    for p in files:
        rows = _lire_dat_irradiance(p, col)
        if not rows:
            continue
        for ts_str, v in rows:
            try:
                dt = datetime.strptime(ts_str[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if dt.year < 2024:        # rejette tests/sentinelles (2015, 2023, 2041)
                continue
            dt = dt + offset          # -> heure locale (WS) ; FSU offset=0
            recs.append((dt, v))
        n_read += 1
        if n_read % 2000 == 0:
            print("      ... %d fichiers lus, %s mesures"
                  % (n_read, format(len(recs), ",")), end="\r")
    print()
    if not recs:
        print("   [IRR-%s] AUCUNE donnee exploitable." % station)
        return pd.DataFrame(columns=["date", "ghi_kWh_m2", "n_min_jour"])

    df = pd.DataFrame(recs, columns=["dt", "wm2"])
    # deduplication (memes minutes presentes dans plusieurs .dat)
    df = df.drop_duplicates(subset=["dt"]).sort_values("dt")
    df["date"] = df["dt"].dt.normalize()
    df["heure"] = df["dt"].dt.hour
    # integration : somme(W/m2)/60min/1000 = kWh/m2 (1 mesure/min)
    daily_energy = df.groupby("date")["wm2"].sum() / 60.0 / 1000.0
    # nb de minutes mesurees en journee (06h-18h) pour juger la couverture
    jour = df[(df["heure"] >= 6) & (df["heure"] < 18)]
    daytime_min = jour.groupby("date")["wm2"].count()
    out = pd.DataFrame({"ghi_kWh_m2": daily_energy})
    out["n_min_jour"] = daytime_min.reindex(out.index).fillna(0).astype(int)
    out = out.reset_index()
    n_tot = len(out)
    out = out[out["n_min_jour"] >= min_daytime_minutes]
    if min_date:
        out = out[out["date"] >= pd.Timestamp(min_date)]
    out = out.reset_index(drop=True)
    print("   [IRR-%s] %d jours bruts -> %d jours bien couverts (>= %d min jour)"
          % (station, n_tot, len(out), min_daytime_minutes))
    if len(out):
        print("            periode %s -> %s ; GHI moyen %.2f kWh/m2/j"
              % (out["date"].min().date(), out["date"].max().date(),
                 out["ghi_kWh_m2"].mean()))
    return out


# ============================================================================
#  PARTIE D - REGRESSIONS
# ============================================================================
def regression(prod_daily, irr_daily, label):
    """Regression journaliere prod_kWh ~ irr (kWh/m2). Renvoie diag + df commun."""
    j = pd.merge(prod_daily[["date", "prod_kWh"]],
                 irr_daily[["date", "ghi_kWh_m2"]], on="date", how="inner")
    j = j.dropna()
    j = j[(j["prod_kWh"] > 0) & (j["ghi_kWh_m2"] > 0)]
    n = len(j)
    if n < 3:
        print("   [REG-%s] trop peu de jours communs (%d)." % (label, n))
        return None, j
    x = j["ghi_kWh_m2"].values
    y = j["prod_kWh"].values
    # droite passant par l'origine : prod = k * irr
    k = float(np.sum(x * y) / np.sum(x * x))
    # droite OLS : prod = a*irr + b
    a, b = np.polyfit(x, y, 1)
    pred = a * x + b
    ss_res = np.sum((y - pred) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    corr = float(np.corrcoef(x, y)[0, 1])
    rmse = float(np.sqrt(np.mean((y - pred) ** 2)))
    diag = {"n_jours": n, "k_origine": k, "a_pente": float(a),
            "b_ordonnee": float(b), "r2": float(r2), "correlation": corr,
            "rmse_kWh": rmse, "rmse_pct": 100 * rmse / y.mean(),
            "perf_ratio_kWh_par_kWh_m2": k,
            "periode": "%s -> %s" % (j["date"].min().date(),
                                     j["date"].max().date())}
    print("   [REG-%s] %d jours | prod=%.1f*irr%+.1f | k0=%.1f | R2=%.3f | r=%.3f | RMSE=%.1f%%"
          % (label, n, a, b, k, r2, corr, diag["rmse_pct"]))
    return diag, j


def comparer_sources(fsu1_daily, ws_daily):
    """Validation croisee FSU1 vs WS sur jours communs."""
    j = pd.merge(fsu1_daily[["date", "ghi_kWh_m2"]].rename(
                    columns={"ghi_kWh_m2": "fsu1"}),
                 ws_daily[["date", "ghi_kWh_m2"]].rename(
                    columns={"ghi_kWh_m2": "ws"}),
                 on="date", how="inner").dropna()
    if len(j) < 3:
        print("   [CROISE] trop peu de jours communs FSU1/WS (%d)." % len(j))
        return None, j
    x, y = j["ws"].values, j["fsu1"].values
    ratio = float(np.mean(y / x))
    corr = float(np.corrcoef(x, y)[0, 1])
    rmse = float(np.sqrt(np.mean((y - x) ** 2)))
    biais = float(np.mean(y - x))
    diag = {"n_jours": len(j), "ratio_fsu1_sur_ws": ratio,
            "correlation": corr, "rmse_kWh_m2": rmse,
            "rmse_pct": 100 * rmse / x.mean(),
            "biais_kWh_m2": biais, "biais_pct": 100 * biais / x.mean(),
            "periode": "%s -> %s" % (j["date"].min().date(),
                                     j["date"].max().date())}
    print("   [CROISE] %d jours | FSU1/WS=%.3f | r=%.3f | RMSE=%.1f%% | biais=%+.1f%%"
          % (len(j), ratio, corr, diag["rmse_pct"], diag["biais_pct"]))
    return diag, j


# ============================================================================
#  PARTIE E - MENSUALISATION + BILAN ANNUEL
# ============================================================================
def lien_mensuel(prod_monthly, irr_monthly):
    """Correlation productible<->irradiance au pas MENSUEL (mois bien couverts).
    Le bruit jour-a-jour du capteur FSU1 se lisse : echelle pertinente pour le
    bilan annuel."""
    pmo = prod_monthly[prod_monthly["coverage"] >= 0.8].copy()
    pmo["prod_jour"] = pmo["prod_kWh"] / pmo["n_jours"]
    irr_j = irr_monthly.set_index("month")["ghi_jour"]
    pmo["irr_jour"] = pmo["month"].map(irr_j)
    j = pmo.dropna(subset=["irr_jour", "prod_jour"])
    if len(j) < 3:
        return {"r": float("nan"), "n_mois": int(len(j)),
                "df": j[["ym", "month"]] if len(j) else j}
    x, y = j["irr_jour"].values, j["prod_jour"].values
    a, b = np.polyfit(x, y, 1)
    r = float(np.corrcoef(x, y)[0, 1])
    print("   [LIEN] mensuel : r=%.3f sur %d mois (pente %.1f kWh/j par kWh/m2/j)"
          % (r, len(j), a))
    return {"r": round(r, 3), "n_mois": int(len(j)),
            "pente": round(float(a), 1), "ord": round(float(b), 1),
            "df": j[["ym", "month", "irr_jour", "prod_jour"]]}


def comparer_WS_FSU1(irr_fsu1, irr_ws, irr_monthly, prod_annuel, kWc):
    """Encrassement de FSU1 (sur l'eau) vs WS (a terre) et son effet : meme
    productible annuel (ancre sur la production reelle), mais GHI et Performance
    Ratio differents selon le capteur de reference. `kWc` = puissance crete
    installee reelle (somme des kwp_inverter de la carte)."""
    if irr_ws is None or not len(irr_ws):
        return None
    ov = pd.merge(irr_fsu1[["date", "ghi_kWh_m2"]].rename(columns={"ghi_kWh_m2": "f1"}),
                  irr_ws[["date", "ghi_kWh_m2"]].rename(columns={"ghi_kWh_m2": "ws"}),
                  on="date").dropna()
    if len(ov) < 3:
        return None
    ratio = float((ov["f1"] / ov["ws"]).mean())     # FSU1/WS (<1 = encrasse)
    ghi_f1 = float(irr_monthly["ghi_kWh_m2"].sum())  # GHI annuel vu par FSU1
    ghi_ws = ghi_f1 / ratio                          # GHI annuel "propre" (WS)
    rendement = prod_annuel / kWc                    # kWh/kWc/an (identique)
    return {
        "ratio_FSU1_sur_WS": round(ratio, 3),
        "encrassement_pct": round(100 * (1 - ratio), 1),
        "n_jours_overlap": int(len(ov)),
        "kWc_installe": round(kWc, 2),
        "rendement_kWh_kWc_an": round(rendement),
        "FSU1": {"GHI_annuel_kWh_m2": round(ghi_f1),
                 "PR": round(rendement / ghi_f1, 2)},
        "WS": {"GHI_annuel_kWh_m2": round(ghi_ws),
               "PR": round(rendement / ghi_ws, 2)},
    }


def reconstruire_parc_complet(daily_inv, carte):
    """Productible 'comme si tout le parc fonctionnait parfaitement'.

    Pour CHAQUE jour et CHAQUE onduleur du parc complet (carte), si l'onduleur
    n'a pas remonte de production > 0 ce jour-la (panne, hors-ligne, trou de
    donnees), on le remplace par la MOYENNE des onduleurs de meme plateforme
    (et meme orientation si renseignee) qui ont produit ce jour-la. A defaut
    (plateforme entierement muette ce jour), on prend la moyenne de tout le parc
    reportant. Ceci neutralise la disponibilite : la variation residuelle du
    productible reflete alors l'irradiance (et la meteo), pas les pannes.
    """
    if carte is None:
        plant = (daily_inv.groupby("date")["kWh"].sum().reset_index()
                          .rename(columns={"kWh": "prod_kWh"}))
        plant["n_rep"] = daily_inv[daily_inv["kWh"] > 0].groupby("date")["sn"].nunique().values
        return plant

    plat = dict(zip(carte["device_sn"], carte["plateforme"]))
    ori = dict(zip(carte["device_sn"], carte["orientation"]))
    fleet = list(carte["device_sn"])
    has_ori = any(v != "" for v in ori.values())

    rep = daily_inv[daily_inv["kWh"] > 0].copy()
    rep["plateforme"] = rep["sn"].map(plat)
    rep["orientation"] = rep["sn"].map(ori)
    if has_ori:
        grp = rep.groupby(["date", "plateforme", "orientation"])["kWh"].mean()
    else:
        grp = rep.groupby(["date", "plateforme"])["kWh"].mean()
    moy_jour = rep.groupby("date")["kWh"].mean()
    rep_idx = rep.set_index(["sn", "date"])["kWh"]

    rows = []
    for d in sorted(daily_inv["date"].unique()):
        tot = 0.0
        n_rep = 0
        for sn in fleet:
            v = rep_idx.get((sn, d), np.nan)
            if pd.notna(v) and v > 0:
                tot += v
                n_rep += 1
            else:
                key = (d, plat[sn], ori[sn]) if has_ori else (d, plat[sn])
                mp = grp.get(key, np.nan)
                if pd.isna(mp):
                    mp = moy_jour.get(d, np.nan)
                if pd.notna(mp):
                    tot += mp
        rows.append({"date": pd.Timestamp(d), "prod_kWh": tot, "n_rep": n_rep})
    plant = pd.DataFrame(rows)
    print("   [PARC] reconstruction parc complet (%d onduleurs) ; "
          "onduleurs reportant/jour : min %d, median %d, max %d"
          % (len(fleet), int(plant["n_rep"].min()),
             int(plant["n_rep"].median()), int(plant["n_rep"].max())))
    return plant


def mensualiser_prod(plant_daily):
    p = plant_daily.copy()
    p["month"] = p["date"].dt.month
    p["ym"] = p["date"].dt.to_period("M").astype(str)
    monthly = (p.groupby(["ym", "month"])
                 .agg(prod_kWh=("prod_kWh", "sum"), n_jours=("date", "nunique"))
                 .reset_index())
    monthly["days_in_month"] = monthly["ym"].apply(lambda s: pd.Period(s).days_in_month)
    monthly["coverage"] = (monthly["n_jours"] / monthly["days_in_month"]).round(3)
    return monthly


def disponibilite_mensuelle(inv):
    """Disponibilite : nb d'onduleurs ACTIFS (kWh>0) par jour et rendement
    moyen par onduleur actif, par mois. Sert a montrer que la variation du
    productible total est surtout pilotee par la disponibilite (pannes), pas par
    l'irradiance (quasi constante sous les tropiques)."""
    act = inv[inv["kWh"] > 0].copy()
    perday = act.groupby("date").agg(prod=("kWh", "sum"),
                                     n_act=("sn", "nunique")).reset_index()
    perday["par_ond"] = perday["prod"] / perday["n_act"]
    perday["ym"] = perday["date"].dt.to_period("M").astype(str)
    g = (perday.groupby("ym")
               .agg(n_act_moy=("n_act", "mean"),
                    prod_moy=("prod", "mean"),
                    rendement_par_ond=("par_ond", "mean"))
               .round(2).reset_index())
    return g


def irradiance_mensuelle(irr_daily):
    """kWh/m2/jour moyen par mois calendaire -> total mensuel."""
    d = irr_daily.copy()
    d["month"] = d["date"].dt.month
    g = d.groupby("month")["ghi_kWh_m2"].mean()
    rows = [{"month": m, "ghi_jour": g[m],
             "ghi_kWh_m2": g[m] * calendar.monthrange(2025, m)[1]}
            for m in g.index]
    return pd.DataFrame(rows)


def bilan_annuel(prod_monthly, irr_monthly, k, months_to_extend,
                 min_coverage=0.8):
    """Complete les mois calendaires sans productible (ou a couverture
    insuffisante) par k * irradiance. Un mois n'est repute 'mesure' que si sa
    couverture (jours mesures / jours du mois) depasse min_coverage : sinon
    (ex. octobre = 1 seul jour) il est estime via l'irradiance."""
    # ne garder comme 'reel' que les (annee-mois) bien couverts, puis moyenner
    pm_ok = prod_monthly[prod_monthly["coverage"] >= min_coverage]
    prod_m = (pm_ok.groupby("month")["prod_kWh"].mean()
                   .rename("prod_reel").reset_index())
    j = pd.merge(irr_monthly[["month", "ghi_kWh_m2"]], prod_m,
                 on="month", how="left")
    have = set(prod_m["month"])
    target = set(months_to_extend) if months_to_extend else (set(range(1, 13)) - have)
    j["prod_estime"] = k * j["ghi_kWh_m2"]
    j["prod_retenu"] = j["prod_reel"]
    j.loc[j["month"].isin(target), "prod_retenu"] = \
        j.loc[j["month"].isin(target), "prod_estime"]
    j["source"] = np.where(j["prod_reel"].notna(), "reel",
                  np.where(j["month"].isin(target), "estime_irr", "-"))
    return j.round(1)


# ============================================================================
#  PARTIE F - GRAPHIQUES
# ============================================================================
def graphiques(reg_diag, reg_df, lien, irr_fsu1, irr_ws, comp,
               bilan, dispo, out_dir, show):
    import matplotlib
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    MOIS = ["jan", "fev", "mar", "avr", "mai", "jun", "jul", "aou", "sep",
            "oct", "nov", "dec"]
    figs = []

    # 1. Regression JOURNALIERE (bruit du capteur FSU1 -> R2 modere)
    if reg_diag is not None:
        fig, ax = plt.subplots(figsize=(7, 6))
        ax.scatter(reg_df["ghi_kWh_m2"], reg_df["prod_kWh"], s=12,
                   alpha=.5, color="tab:blue")
        xs = np.linspace(0, reg_df["ghi_kWh_m2"].max() * 1.05, 50)
        ax.plot(xs, reg_diag["a_pente"] * xs + reg_diag["b_ordonnee"], "r-",
                label="prod = %.1f*irr %+.1f\nR2=%.3f, r=%.3f (n=%d j)"
                % (reg_diag["a_pente"], reg_diag["b_ordonnee"],
                   reg_diag["r2"], reg_diag["correlation"], reg_diag["n_jours"]))
        ax.set_xlabel("Irradiance journaliere FSU1 (kWh/m2)")
        ax.set_ylabel("Productible parc complet (kWh/j)")
        ax.set_title("Journalier : lien bruite par le capteur FSU1")
        ax.legend(); ax.grid(alpha=.3); fig.tight_layout()
        figs.append(("01_regression_journaliere.png", fig))

    # 2. Lien MENSUEL (le pertinent : bruit lisse -> r fort)
    if lien is not None and "df" in lien and len(lien["df"]) >= 3:
        d = lien["df"]
        fig, ax = plt.subplots(figsize=(7, 6))
        ax.scatter(d["irr_jour"], d["prod_jour"], s=60, color="tab:blue")
        for _, rr in d.iterrows():
            ax.annotate(str(rr["ym"]), (rr["irr_jour"], rr["prod_jour"]),
                        fontsize=8, xytext=(4, 4), textcoords="offset points")
        xs = np.linspace(d["irr_jour"].min() * .95, d["irr_jour"].max() * 1.05, 20)
        ax.plot(xs, lien["pente"] * xs + lien["ord"], "r-",
                label="r = %.2f (n=%d mois)" % (lien["r"], lien["n_mois"]))
        ax.set_xlabel("Irradiance FSU1 (kWh/m2/jour)")
        ax.set_ylabel("Productible parc complet (kWh/jour)")
        ax.set_title("Lien MENSUEL productible <-> irradiance (parc complet)")
        ax.legend(); ax.grid(alpha=.3); fig.tight_layout()
        figs.append(("02_lien_mensuel.png", fig))

    # 3. Encrassement : irradiance FSU1 (sur l'eau) vs WS (a terre)
    if len(irr_ws):
        fig, ax = plt.subplots(figsize=(9, 5))
        im1 = irradiance_mensuelle(irr_fsu1)
        im2 = irradiance_mensuelle(irr_ws)
        ax.plot(im1["month"], im1["ghi_jour"], "o-", color="tab:orange",
                label="FSU1 sur l'eau (encrassee)")
        ax.plot(im2["month"], im2["ghi_jour"], "s--", color="tab:purple",
                label="WS a terre (propre)")
        ax.set_xticks(range(1, 13)); ax.set_xticklabels(MOIS)
        ax.set_ylabel("Irradiance (kWh/m2/jour)")
        ttl = "Encrassement FSU1 vs WS"
        if comp:
            ttl += " : FSU1 lit %.0f%% sous WS" % comp["encrassement_pct"]
        ax.set_title(ttl)
        ax.legend(); ax.grid(alpha=.3); fig.tight_layout()
        figs.append(("03_encrassement_FSU1_WS.png", fig))

    # 4. Disponibilite onduleurs vs rendement unitaire
    if dispo is not None and len(dispo):
        fig, ax = plt.subplots(figsize=(10, 5))
        dd = dispo.reset_index(drop=True)
        ax.bar(range(len(dd)), dd["n_act_moy"], color="tab:red", alpha=.6,
               label="onduleurs actifs/jour")
        ax.set_xticks(range(len(dd))); ax.set_xticklabels(dd["ym"], rotation=45)
        ax.set_ylabel("Onduleurs actifs (moy/jour)", color="tab:red")
        ax2 = ax.twinx()
        ax2.plot(range(len(dd)), dd["rendement_par_ond"], "o-",
                 color="tab:green", label="kWh/onduleur actif/jour")
        ax2.set_ylabel("Rendement par onduleur (kWh/j)", color="tab:green")
        ax2.set_ylim(0, 3)
        ax.set_title("Disponibilite onduleurs vs rendement unitaire")
        fig.tight_layout()
        figs.append(("04_disponibilite.png", fig))

    # 5. Bilan annuel parc complet
    fig, ax = plt.subplots(figsize=(11, 5))
    b = bilan.sort_values("month")
    colors = b["source"].map({"reel": "tab:blue", "estime_irr": "tab:green",
                              "-": "lightgray"})
    ax.bar(b["month"], b["prod_retenu"].fillna(0), color=colors)
    ax.set_xticks(range(1, 13)); ax.set_xticklabels(MOIS)
    ax.set_ylabel("Productible mensuel (kWh)")
    tot = b["prod_retenu"].sum()
    ax.set_title("Productible annuel PARC COMPLET = %.1f MWh "
                 "(bleu = mesure, vert = estime via irradiance)" % (tot / 1000))
    ax.grid(axis="y", alpha=.3); fig.tight_layout()
    figs.append(("05_productible_annuel.png", fig))

    for name, fig in figs:
        fig.savefig(os.path.join(out_dir, name), dpi=120)
    print("[GRAPHIQUES] %d figures -> %s" % (len(figs), out_dir))
    if show:
        plt.show()
    else:
        import matplotlib.pyplot as plt
        plt.close("all")


# ============================================================================
#  MAIN
# ============================================================================
def main():
    c = CONFIG
    os.makedirs(c["out_dir"], exist_ok=True)
    print("=" * 70)
    print("PRODUCTIBLE RAIATEA - IRRADIANCE SUR SITE (FSU1 + WS)")
    print("=" * 70)

    # A. Productible journalier (cache si dispo, sinon parse Solarman)
    print("\n[A] Productible Solarman ...")
    cache = c.get("inv_daily_cache")
    if cache and os.path.exists(cache):
        inv = pd.read_csv(cache, dtype={"sn": str})
        inv["date"] = pd.to_datetime(inv["date"])
        print("   [PROD] cache lu : %s (%d lignes)" % (cache, len(inv)))
    else:
        inv = productible_par_onduleur(c["solarman_files"],
                                       c["prod_utc_offset_hours"], c["chunksize"])
        if len(inv) and cache:
            inv.to_csv(cache, index=False)
    if not len(inv):
        print("[!] Aucun productible lu."); return
    carte = charger_carte(c["carte_csv"])
    if c.get("mode_parc_complet", True):
        # "comme si tout marchait" : chaque onduleur absent = ses voisins
        plant_daily = reconstruire_parc_complet(inv, carte)
    else:
        plant_daily = corriger_pannes(inv, carte)
    plant_daily = plant_daily.sort_values("date").reset_index(drop=True)
    print("   productible : %d onduleurs, %d jours (%s -> %s)"
          % (inv["sn"].nunique(), plant_daily["date"].nunique(),
             plant_daily["date"].min().date(), plant_daily["date"].max().date()))

    # B. Irradiance journaliere sur site (cache CSV si dispo)
    print("\n[B] Irradiance sur site ...")

    def _irr(station, globs, col, offset, cache_path):
        if c.get("use_irr_cache") and cache_path and os.path.exists(cache_path):
            d = pd.read_csv(cache_path)
            d["date"] = pd.to_datetime(d["date"])
            print("   [IRR-%s] cache lu : %s (%d jours)"
                  % (station, cache_path, len(d)))
            return d
        d = irradiance_journaliere(c["capteurs_dir"], globs, col, station,
                                   offset, c["min_daytime_minutes"],
                                   c.get("deploiement_min_date"))
        if cache_path and len(d):
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            d.to_csv(cache_path, index=False)
        return d

    irr_fsu1 = _irr("FSU1", c["fsu1_glob"], c["fsu1_irr_col"], 0,
                    c.get("irr_cache_fsu1"))
    irr_ws = _irr("WS", c["ws_glob"], c["ws_irr_col"],
                  c["ws_utc_offset_hours"], c.get("irr_cache_ws"))

    # C. Regression journaliere productible <-> FSU1
    print("\n[C] Regression journaliere (reference FSU1) ...")
    reg_diag, reg_df = regression(plant_daily, irr_fsu1, "FSU1")
    if len(irr_ws):
        reg_ws_diag, _ = regression(plant_daily, irr_ws, "WS")
    else:
        reg_ws_diag = None

    # D. Validation croisee FSU1 vs WS
    print("\n[D] Validation croisee FSU1 vs WS ...")
    if len(irr_ws):
        croise_diag, croise_df = comparer_sources(irr_fsu1, irr_ws)
    else:
        croise_diag, croise_df = None, pd.DataFrame()

    # E. Mensualisation + bilan annuel
    print("\n[E] Bilan annuel ...")
    prod_monthly = mensualiser_prod(plant_daily)
    irr_monthly = irradiance_mensuelle(irr_fsu1)
    dispo = disponibilite_mensuelle(inv)
    k = reg_diag["k_origine"] if reg_diag else float("nan")
    bilan = bilan_annuel(prod_monthly, irr_monthly, k, c["months_to_extend"])
    tot = bilan["prod_retenu"].sum()

    # lien MENSUEL (le plus pertinent : le bruit journalier du capteur se lisse)
    lien = lien_mensuel(prod_monthly, irr_monthly)

    # puissance crete installee reelle (carte enrichie via onduleurs_map.json)
    if carte is not None and "kwp_inverter" in carte.columns:
        kWc = pd.to_numeric(carte["kwp_inverter"], errors="coerce").sum()
    else:
        kWc = (len(carte) if carte is not None else 58) * 0.8
    # comparaison encrassement WS vs FSU1 + rendement / performance ratio
    comp = comparer_WS_FSU1(irr_fsu1, irr_ws, irr_monthly, tot, kWc)

    print("\n--- DISPONIBILITE ONDULEURS ---")
    print(dispo.to_string(index=False))
    print("\n--- BILAN ANNUEL (parc complet : reel + estime via irradiance) ---")
    print(bilan[["month", "ghi_kWh_m2", "prod_reel", "prod_estime",
                 "prod_retenu", "source"]].to_string(index=False))
    print("\n  Productible annuel (parc complet) : %.0f kWh = %.1f MWh"
          % (tot, tot / 1000))
    print("  Lien mensuel productible<->irradiance : r = %.3f" % lien["r"])
    if comp:
        print("\n--- ENCRASSEMENT FSU1 (sur l'eau) vs WS (a terre) ---")
        print("  FSU1 lit %.0f%% sous WS (ratio %.3f)"
              % (comp["encrassement_pct"], comp["ratio_FSU1_sur_WS"]))
        print("  GHI annuel  : FSU1=%d | WS=%d kWh/m2/an"
              % (comp["FSU1"]["GHI_annuel_kWh_m2"], comp["WS"]["GHI_annuel_kWh_m2"]))
        print("  Puissance installee : %.1f kWc (carte enrichie) ; "
              "rendement %d kWh/kWc/an"
              % (comp["kWc_installe"], comp["rendement_kWh_kWc_an"]))
        print("  Perf. Ratio : FSU1=%.2f (surestime) | WS=%.2f (realiste)"
              % (comp["FSU1"]["PR"], comp["WS"]["PR"]))

    # F. Sorties CSV
    od = c["out_dir"]
    plant_daily.to_csv(os.path.join(od, "productible_journalier.csv"), index=False)
    irr_fsu1.to_csv(os.path.join(od, "irradiance_journaliere_FSU1.csv"), index=False)
    if len(irr_ws):
        irr_ws.to_csv(os.path.join(od, "irradiance_journaliere_WS.csv"), index=False)
    if reg_df is not None:
        reg_df.to_csv(os.path.join(od, "couplage_journalier.csv"), index=False)
    prod_monthly.to_csv(os.path.join(od, "productible_mensuel.csv"), index=False)
    irr_monthly.to_csv(os.path.join(od, "irradiance_mensuelle_FSU1.csv"), index=False)
    dispo.to_csv(os.path.join(od, "disponibilite_mensuelle.csv"), index=False)
    bilan.to_csv(os.path.join(od, "bilan_annuel.csv"), index=False)
    if comp:
        pd.DataFrame([
            {"station": "FSU1 (sur l'eau, encrassee)", **comp["FSU1"]},
            {"station": "WS (a terre, propre)", **comp["WS"]},
        ]).to_csv(os.path.join(od, "comparaison_WS_FSU1.csv"), index=False)
    lien_json = {kk: vv for kk, vv in lien.items() if kk != "df"}
    diags = {"regression_FSU1": reg_diag, "lien_mensuel": lien_json,
             "comparaison_WS_FSU1": comp,
             "productible_annuel_parc_complet_kWh": float(tot), "k_retenu": k}
    with open(os.path.join(od, "diagnostics.json"), "w", encoding="utf-8") as fh:
        json.dump(diags, fh, indent=2, ensure_ascii=False)

    # G. Graphiques
    graphiques(reg_diag, reg_df, lien, irr_fsu1, irr_ws, comp,
               bilan, dispo, od, c["show_plots"])
    print("\nTermine. Sorties dans : %s" % od)


if __name__ == "__main__":
    main()
