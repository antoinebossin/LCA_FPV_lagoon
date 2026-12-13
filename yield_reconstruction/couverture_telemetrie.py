# -*- coding: utf-8 -*-
"""Fenetre de telemetrie Solarman par onduleur et par jour.

POURQUOI CE FICHIER EXISTE
--------------------------
`Etdy_ge0` est un COMPTEUR CUMULE remis a zero a minuit. Le pipeline en prend
le `max()` de la journee : c'est donc l'energie a la DERNIERE REMONTEE, pas
l'energie du jour. Quand le flux Solarman s'arrete a midi, la journee est
enregistree a sa valeur de midi et comptee comme une journee complete.

Consequence mesuree sur 2025-10-30 -> 2026-04-26 : 11 jours sur 177 sont
tronques, soit -2,8 % sur le productible. L'energie a bien ete produite ; ce
n'est pas une perte du systeme, c'est un trou de collecte.

Corollaire, contre-intuitif mais important : le compteur etant CUMULE, une
telemetrie qui DEMARRE tard ne perd rien. Le 2025-11-12, premier enregistrement
a 12h09, la valeur de 17h45 contient quand meme toute la matinee. **Seule
l'heure de FIN compte.**

CE QUE LE SCRIPT FAIT
---------------------
Il balaie les CSV Solarman en ne lisant que deux colonnes (Device SN,
Timestamp) et ecrit, par (sn, jour local), la premiere et la derniere remontee,
le nombre d'enregistrements, et la fraction de l'energie du jour reputee
captee.

La fraction est donnee par le profil sinusoidal d'un jour clair entre le lever
(5h36) et le coucher (18h24) :

    F(h) = (1 - cos(pi (h - lever) / (coucher - lever))) / 2

A midi solaire (12h06 a Raiatea, longitude -151,50 pour un meridien -150),
F = 0,50 : une journee coupee a midi a perdu la moitie de son energie.

Usage :
    python couverture_telemetrie.py            # ecrit cache_telemetrie.csv
    python couverture_telemetrie.py --force    # meme si le cache existe

Duree : ~3 min pour 8,6 Go (lecture sequentielle, aucune analyse JSON).
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import os
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
ACV = os.path.abspath(os.path.join(ICI, "..", ".."))

FICHIERS = [
    os.path.join(ACV, "API_Solarman", f) for f in (
        "solarman_hourly_data.20250801_20251031.csv",
        "solarman_hourly_data.20251101_20251231.csv",
        "solarman_hourly_data.20260101_20260331.csv",
        "solarman_hourly_data.20260401_20260531.csv",
    )
]
SORTIE = os.path.join(ICI, "cache_telemetrie.csv")

DECALAGE_H = -10          # Tahiti, UTC-10, pas d'heure d'ete
LEVER, COUCHER = 5.6, 18.4
COL_SN, COL_TS = 5, 6     # index 0 : Device SN, Timestamp


def part_captee(h_fin: float) -> float:
    """Fraction de l'energie du jour acquise a l'heure locale `h_fin`."""
    h = min(max(h_fin, LEVER), COUCHER)
    return (1 - math.cos(math.pi * (h - LEVER) / (COUCHER - LEVER))) / 2


def balayer(chemins):
    """{(sn, jour): [n, ts_min, ts_max]} — lecture sequentielle, memoire O(sn*jours)."""
    acc = {}
    decalage = DECALAGE_H * 3600
    for chemin in chemins:
        if not os.path.exists(chemin):
            print("   ⚠ absent : %s" % os.path.basename(chemin))
            continue
        print("   lecture %s ..." % os.path.basename(chemin))
        with open(chemin, "r", encoding="utf-8", errors="replace", newline="") as f:
            f.readline()                      # en-tete
            for ligne in f:
                # Les 7 premiers champs ne contiennent pas de virgule ; le JSON
                # « Raw Data » est en dernier et n'est jamais lu.
                bouts = ligne.split(",", 7)
                if len(bouts) < 7:
                    continue
                ts = bouts[COL_TS]
                if not ts.isdigit():
                    continue
                ts = int(ts)
                cle = (bouts[COL_SN], (ts + decalage) // 86400)
                e = acc.get(cle)
                if e is None:
                    acc[cle] = [1, ts, ts]
                else:
                    e[0] += 1
                    if ts < e[1]:
                        e[1] = ts
                    if ts > e[2]:
                        e[2] = ts
    return acc


def main():
    if os.path.exists(SORTIE) and "--force" not in sys.argv:
        print("cache deja present : %s  (--force pour le refaire)" % SORTIE)
        return
    print("Balayage des exports Solarman ...")
    acc = balayer(FICHIERS)
    print("   %d couples (onduleur, jour)" % len(acc))

    def locale(ts):
        return dt.datetime.utcfromtimestamp(ts + DECALAGE_H * 3600)

    with open(SORTIE, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sn", "date", "h_debut", "h_fin", "n_records", "part_captee"])
        for (sn, jour), (n, tmin, tmax) in sorted(acc.items()):
            d, fi = locale(tmin), locale(tmax)
            h_deb = d.hour + d.minute / 60
            h_fin = fi.hour + fi.minute / 60
            w.writerow([sn, d.strftime("%Y-%m-%d"), round(h_deb, 3),
                        round(h_fin, 3), n, round(part_captee(h_fin), 4)])
    print("ecrit : %s" % SORTIE)


if __name__ == "__main__":
    main()
