# -*- coding: utf-8 -*-
"""Diagnostic du parc onduleur par onduleur, croisé avec la position physique.

REMPLACE les scripts jetables du 17/09 — `productible_par_plateforme.py`,
`pr_par_plateforme.py`, `diagnostic_pr.py`, `dispersion_onduleurs.py`. Ceux-là
enjambaient la panne du 18/02/2026 et confondaient bruit et perte : leurs
chiffres sont à jeter.

────────────────────────────────────────────────────────────────────────────
TROIS PRÉCAUTIONS, CHACUNE POUR UN PIÈGE RENCONTRÉ

1. LA FENÊTRE SAINE. `carte_onduleurs.csv` porte `panne_depuis` : 19 onduleurs
   sur 58 tombent LE MÊME JOUR, le 18/02/2026. Dix-neuf pannes matérielles
   simultanées n'existent pas — c'est un événement unique. Toute statistique
   qui enjambe cette date mesure la panne, pas les onduleurs. On s'arrête la
   veille.

2. ASSEZ DE JOURS PAR MOIS. Sur la fenêtre saine, novembre 2025 ne compte
   qu'UN jour à parc complet. Un mois à un jour n'est pas un mois : il donne
   des variations spectaculaires qui ne sont que du bruit. Les mois sous
   `JOURS_MIN` sont écartés du test saisonnier.

3. LE BRUIT N'EST PAS UNE PERTE. « Si tout produisait comme la médiane » est
   une mesure trompeuse : la moitié des onduleurs est SOUS la médiane par
   construction, même dans un parc parfait. On chiffre donc ce biais par
   permutation — on rebat les étiquettes d'onduleur à l'intérieur de chaque
   journée, ce qui détruit tout effet propre à un onduleur en gardant la
   dispersion du jour — et on ne retient que l'écart à ce témoin.

────────────────────────────────────────────────────────────────────────────
NORMALISATION

Deux onduleurs d'une même plateforme portent des modules identiques et voient
la même irradiance à la même seconde : leur production par kWc doit être la
même à quelques pour cent près, quel que soit le temps. Diviser par la médiane
de la plateforme CE JOUR-LÀ efface la météo, la saison et l'irradiance.

Le kWc vient de `kwp_inverter`, qui tient le nombre réel de panneaux : 2 sur
S1/S2/S3, 4 sur S4, 1 seul pour 24032107E3. Ce dernier est exclu du calcul de
la médiane — un seul panneau sur un onduleur de 800 W travaille à charge très
partielle, ses pertes fixes pèsent double par kWc — mais reste affiché à part.

────────────────────────────────────────────────────────────────────────────
PANNE OU OMBRE ?

Une ombre portée suit la course du soleil : son effet varie de mois en mois.
Une panne ne varie pas. C'est le seul discriminant accessible sans aller sur
place, et avec trois mois exploitables il donne une indication, pas une preuve.
"""
import pandas as pd
import numpy as np
import pathlib

ICI = pathlib.Path(__file__).resolve().parent
JOURS_MIN = 10            # mois en dessous : écarté du test saisonnier
SEUIL_FAIBLE = 0.90       # un onduleur dont le p75 journalier reste sous ça
GRAINE = 0

LIB = {"S1": "SH81 opaque 19 %", "S2": "SH51 opaque 51 %",
       "S3": "SH81-UV semi-transp. 19 %", "S4": "SH51-UV semi-transp. 51 %"}

carte = pd.read_csv(ICI / "carte_onduleurs.csv", dtype={"device_sn": str})
jour = pd.read_csv(ICI / "cache_inv_daily.csv", dtype={"sn": str},
                   parse_dates=["date"])

# ══ 1. fenêtre saine ══════════════════════════════════════════════════════
print("── Pannes déclarées dans la carte ──")
for dt, g in carte.dropna(subset=["panne_depuis"]).groupby("panne_depuis"):
    par_plat = g.modalite.value_counts().sort_index()
    print(f"  {dt} : {len(g):2d} onduleur(s)  "
          + ", ".join(f"{k} ×{v}" for k, v in par_plat.items()))
premiere = pd.to_datetime(carte.panne_depuis.dropna()).min()

d = jour.merge(carte, left_on="sn", right_on="device_sn")
d = d[(d.kWh > 0) & (d.date < premiere)]
presents = d.groupby("date").sn.nunique()
complets = presents[presents >= 0.95 * len(carte)].index
d = d[d.date.isin(complets)]
d["mois"] = d.date.dt.to_period("M")

par_mois = pd.Series(complets).dt.to_period("M").value_counts().sort_index()
print(f"\n── Fenêtre saine : {d.date.min().date()} → {d.date.max().date()} ──")
print("   jours à parc complet : " +
      " | ".join(f"{m} {n}" for m, n in par_mois.items()))
mois_ok = [m for m, n in par_mois.items() if n >= JOURS_MIN]
print(f"   mois exploitables (≥ {JOURS_MIN} jours) : "
      + ", ".join(str(m) for m in mois_ok))

# ══ 2. performance relative ═══════════════════════════════════════════════
d["rendement"] = d.kWh / d.kwp_inverter
med = (d[d.nb_panneaux > 1].groupby(["date", "modalite"])
       .rendement.median().rename("med"))
d = d.join(med, on=["date", "modalite"])
d["relatif"] = d.rendement / d["med"]

perf = (d.groupby(["modalite", "device_sn", "ligne_min", "col_min",
                   "nb_panneaux", "etat"])
        .agg(jours=("date", "count"),
             median=("relatif", "median"),
             p75=("relatif", lambda s: s.quantile(0.75)))
        .reset_index().sort_values(["modalite", "median"]))

# ══ 3. qui est SYSTÉMATIQUEMENT bas ═══════════════════════════════════════
# Critère robuste : même ses bons jours (p75) restent sous le seuil. Un
# onduleur simplement bruyant repasse au-dessus un jour sur quatre.
faibles = perf[(perf.p75 < SEUIL_FAIBLE) & (perf.nb_panneaux > 1)]
print(f"\n── Systématiquement bas : p75 journalier < {SEUIL_FAIBLE} ──")
print("   (même un jour sur quatre, cet onduleur ne rattrape pas ses voisins)\n")
if len(faibles):
    t = faibles[["modalite", "device_sn", "ligne_min", "col_min",
                 "median", "p75", "jours", "etat"]].copy()
    t.columns = ["plat.", "n° de série", "ligne", "col", "médiane", "p75",
                 "jours", "état carte"]
    print(t.to_string(index=False, float_format=lambda x: f"{x:.2f}"))
else:
    print("   aucun")

cas1 = perf[perf.nb_panneaux == 1]
if len(cas1):
    r = cas1.iloc[0]
    print(f"\n   cas à part — {r.device_sn} (S3, ligne {r.ligne_min}, "
          f"col {r.col_min}) ne porte qu'UN panneau : médiane {r['median']:.2f}.")
    print("   Attendu un peu sous 1 (pertes fixes de l'onduleur réparties sur")
    print("   moitié moins de puissance), pas à ce point — à regarder sur place.")

# ══ 4. ce que ça coûte, et est-ce du bruit ? ══════════════════════════════
# ⚠ La mesure « et si tout ce qui est sous la médiane produisait la médiane ? »
# a été écartée : elle ne dépend que de la DISTRIBUTION des valeurs du jour,
# pas de QUEL onduleur les porte. Elle est donc invariante par permutation et
# ne sait pas distinguer un parc sain bruyant d'un parc à onduleurs dégradés.
#
# Ce qui distingue les deux, c'est la PERSISTANCE : le même onduleur bas jour
# après jour. Le témoin rebat donc les étiquettes à l'intérieur de chaque
# journée, puis recompte combien d'onduleurs restent systématiquement bas. Si
# la traîne n'était que du bruit, ce nombre serait nul.
print("\n── Est-ce du bruit ? Témoin par permutation ──")
sain = d[d.nb_panneaux > 1]
rng = np.random.default_rng(GRAINE)

def compter(df):
    q = df.groupby("device_sn").relatif.quantile(0.75)
    return int((q < SEUIL_FAIBLE).sum()), float(
        df.groupby("device_sn").relatif.median().std())

obs_n, obs_sd = compter(sain)
tn, tsd = [], []
for _ in range(200):
    m = sain.copy()
    m["relatif"] = (m.groupby(["date", "modalite"], group_keys=False)
                    .relatif.apply(lambda s: pd.Series(rng.permutation(s.values),
                                                       index=s.index)))
    a, b = compter(m)
    tn.append(a); tsd.append(b)

print(f"   onduleurs systématiquement bas   observé {obs_n:2d}   "
      f"témoin {np.mean(tn):4.1f} ± {np.std(tn):.1f}")
print(f"   écart-type des médianes          observé {obs_sd:.3f}   "
      f"témoin {np.mean(tsd):.3f} ± {np.std(tsd):.3f}")
if np.std(tn) > 0:
    print(f"   → l'observé est à {(obs_n - np.mean(tn)) / max(np.std(tn), 1e-9):.1f} "
          f"écarts-types du bruit pur")
print("\n   La permutation garde la dispersion de chaque journée mais détruit")
print("   tout effet propre à un onduleur. Ce qui survit est de la persistance.")

print("\n── Coût des onduleurs systématiquement bas ──")
poids = carte.groupby("modalite").kwp_inverter.sum()
poids = poids / poids.sum()
cout_parc = 0.0
for m, g in perf[perf.nb_panneaux > 1].groupby("modalite"):
    ref = g["median"].median()
    manque = (ref - g.loc[g.p75 < SEUIL_FAIBLE, "median"]).sum()
    part = manque / g["median"].sum()
    cout_parc += part * poids[m]
    print(f"   {LIB[m]:<28} {(g.p75 < SEUIL_FAIBLE).sum()} onduleur(s)  "
          f"{part*100:4.1f} % de la plateforme")
print(f"   {'PARC (pondéré par les kWc)':<28}   "
      f"{'':11s}{cout_parc*100:4.1f} % de la production")

# ══ 5. la grille ══════════════════════════════════════════════════════════
print("\n── Performance relative par position (médiane sur la fenêtre saine) ──")
print("   1.00 = médiane de la plateforme · « · » = pas d'onduleur ici\n")
for m in sorted(perf.modalite.unique()):
    g = perf[perf.modalite == m]
    print(f"  {LIB[m]}")
    cols = sorted(g.col_min.unique())
    print("          " + "".join(f" c{c:<5}" for c in cols))
    for li in sorted(g.ligne_min.unique()):
        cells = []
        for c in cols:
            v = g[(g.ligne_min == li) & (g.col_min == c)]
            if len(v):
                r = v.iloc[0]
                marque = "*" if (r.p75 < SEUIL_FAIBLE and r.nb_panneaux > 1) else " "
                cells.append(f" {r['median']:.2f}{marque} ")
            else:
                cells.append("  ·    ")
        print(f"   ligne{li}  " + "".join(cells))
    print()
print("   * = systématiquement bas")

# ══ 6. panne ou ombre ═════════════════════════════════════════════════════
print("\n── Signature mensuelle des onduleurs systématiquement bas ──")
sm = d[d.device_sn.isin(faibles.device_sn) & d.mois.isin(mois_ok)]
if len(sm) and len(mois_ok) >= 2:
    t = sm.pivot_table(index="device_sn", columns="mois", values="relatif",
                       aggfunc="median").round(2)
    print(t.to_string())
    et = (t.max(axis=1) - t.min(axis=1)).sort_values(ascending=False)
    print(f"\n   étendue sur {len(mois_ok)} mois :")
    for sn, e in et.items():
        v = "varie — piste ombrage" if e >= 0.15 else "stable — piste panne/matériel"
        print(f"     {sn}  {e:.2f}  {v}")
    print(f"\n   ⚠ {len(mois_ok)} mois seulement : c'est une indication, pas une preuve.")
else:
    print("   pas assez de mois exploitables pour trancher")

perf.to_csv(ICI / "diagnostic_parc.csv", index=False)
print(f"\nécrit : diagnostic_parc.csv ({len(perf)} onduleurs)")
