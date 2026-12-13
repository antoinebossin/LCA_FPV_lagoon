# -*- coding: utf-8 -*-
"""Productible corrige de la centrale de Raiatea.

Le pipeline de reference (`estimation_productible_onsite.py`) reste INTACT et
reste la valeur publiee tant qu'on n'a pas tranche. Ce script en rejoue la
chaine avec cinq corrections, chacune activable et chacune chiffree, et ecrit
ses sorties dans `sortie_corrigee/`.

LES CINQ CORRECTIONS
--------------------
1. TRONCATURE TELEMETRIQUE  (bug de mesure)
   `Etdy_ge0` est un compteur cumule remis a zero a minuit, et le pipeline en
   prend le max() : c'est donc l'energie a la DERNIERE remontee. Quand le flux
   Solarman s'arrete a midi, la journee est enregistree a sa valeur de midi.
   On divise par la fraction du jour reellement captee (cache_telemetrie.csv).
   L'energie a ete produite : ce n'est pas une perte du systeme.

2. JOURS SANS AUCUNE DONNEE  (rien a mesurer)
   Retires du calcul au lieu d'etre comptes comme des journees a zero.

3. JOURS OU TOUT LE PARC EST A TERRE  (coupure de site)
   Detection : ratio journalier < 0,60 x la mediane, ET dispersion entre
   onduleurs < 0,20. C'est cette seconde condition qui fait la preuve : quand
   38 onduleurs sont tous bas ET tous d'accord entre eux, la cause est le site,
   pas les onduleurs.

4. ARRET PROLONGE D'UNE MODALITE  (plateforme coupee)
   Suite d'au moins 5 jours consecutifs ou une modalite entiere produit moins
   de 10 % de sa normale. Cas connu : S1 du 26/01 au 04/02/2026, dix jours.

5. ONDULEURS CHRONIQUEMENT BAS  (defaut de cablage ou de module)
   Indice median < 0,80 alors qu'ils produisent tous les jours. Leurs cellules
   sont marquees ABSENTES : la reconstruction par les voisins de meme modalite
   les remplace, exactement comme un onduleur en panne.

CE QUI CHANGE AUSSI, ET QUI COMPTE AUTANT
-----------------------------------------
`k` (la pente productible <-> irradiance) est recalcule sur les SEULS jours
valides. Dans le pipeline de reference il est tire de tous les jours, coupures
et journees tronquees comprises : il est donc biaise BAS. Comme il sert a
estimer les six mois manquants (mai->octobre), soit la moitie du bilan annuel,
ce biais se propage a toute l'annee.

Le comblement se fait PAR MODALITE : une modalite dont tous les onduleurs sont
invalides un jour donne est comblee par k_modalite x irradiance du jour, et non
par ses voisins — qui sont eux aussi a terre.

Usage :
    python productible_corrige.py
    python productible_corrige.py --sans 5      # desactive la correction 5
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

import estimation_productible_onsite as ref

ICI = os.path.dirname(os.path.abspath(__file__))
SORTIE = os.path.join(ICI, "sortie_corrigee")

# ── seuils de detection, tous explicites ────────────────────────────────
SEUIL_PARC_HS = 0.60       # x la mediane du ratio journalier
SEUIL_DISPERSION = 0.20    # ecart-type entre onduleurs, un jour donne
SEUIL_MODALITE_HS = 0.10   # x la normale de la modalite
DUREE_MIN_ARRET = 5        # jours consecutifs
SEUIL_MUET = 0.05          # kWh/jour en dessous : onduleur muet, donc absent
PART_KWC_MIN = 0.30        # part minimale de la modalite qui doit reporter
SEUIL_FAIBLE = 0.80        # indice median d'un onduleur
MIN_JOURS_FAIBLE = 60      # ne juger qu'un onduleur suffisamment observe
PLANCHER_CAPTE = 0.30      # au-dela, la correction de troncature n'a plus de sens


def _titre(n, texte):
    print("\n" + "-" * 68)
    print(" %s  %s" % (n, texte))
    print("-" * 68)


# ════════════════════════════════════════════════════════════════════════
def charger(config):
    inv = pd.read_csv(config["inv_daily_cache"], dtype={"sn": str})
    inv["date"] = pd.to_datetime(inv["date"])
    carte = ref.charger_carte(config["carte_csv"])
    # `charger_carte` renvoie un DataFrame en TEXTE indexe par position. Ici on
    # a besoin d'un index par numero de serie et de colonnes numeriques, sinon
    # `.sum()` concatene les chaines et `carte.loc[sn]` ne trouve rien.
    for col in ("kwp_inverter", "nb_panneaux", "num", "ligne_min", "col_min"):
        if col in carte.columns:
            carte[col] = pd.to_numeric(carte[col], errors="coerce")
    carte = carte.set_index("device_sn")
    irr = pd.read_csv(config["irr_cache_fsu1"])
    irr["date"] = pd.to_datetime(irr["date"])
    tel = pd.read_csv(os.path.join(ICI, "cache_telemetrie.csv"), dtype={"sn": str})
    tel["date"] = pd.to_datetime(tel["date"])
    return inv, carte, irr, tel


def correction_1_troncature(inv, tel):
    _titre("1.", "troncature telemetrique")
    m = inv.merge(tel[["sn", "date", "h_fin", "part_captee"]], on=["sn", "date"],
                  how="left")
    assert len(m) == len(inv), "la jointure telemetrie duplique des lignes"
    sans = m.part_captee.isna().sum()
    tronq = (m.part_captee < 0.995).fillna(False)
    m["kWh_brut"] = m["kWh"]
    m["kWh"] = np.where(tronq, m["kWh"] / np.clip(m.part_captee, PLANCHER_CAPTE, None),
                        m["kWh"])
    gain = m["kWh"].sum() - m["kWh_brut"].sum()
    jours = m.loc[tronq, "date"].nunique()
    print("   %d couples (onduleur, jour) tronques sur %d jours" % (tronq.sum(), jours))
    print("   %d couples sans telemetrie appariee (laisses tels quels)" % sans)
    print("   +%.0f kWh  (%+.1f %%)" % (gain, 100 * gain / m["kWh_brut"].sum()))
    return m


def _matrices(inv, carte):
    jours = pd.date_range(inv.date.min(), inv.date.max(), freq="D")
    piv = inv.pivot_table(index="date", columns="sn", values="kWh",
                          aggfunc="sum").reindex(jours)
    sn = [s for s in piv.columns if s in carte.index]
    piv = piv[sn]
    kwp = carte.loc[sn, "kwp_inverter"]
    return jours, piv, kwp


def detecter(inv, carte, irr):
    """Renvoie (jours_vides, jours_parc_hs, arrets_modalite, onduleurs_faibles)."""
    jours, piv, kwp = _matrices(inv, carte)
    piv = piv.mask(piv.le(SEUIL_MUET))     # un onduleur muet n'est pas une mesure
    irr_s = irr.set_index("date")["ghi_kWh_m2"].reindex(jours)

    _titre("2.", "jours sans aucune donnee")
    vides = list(jours[piv.notna().sum(axis=1) == 0])
    print("   %s" % ([str(d.date()) for d in vides] or "aucun"))

    sains = [s for s in piv.columns if carte.loc[s, "etat"] == "ok"]
    ratio = piv[sains].div(kwp[sains], axis=1).div(irr_s, axis=0)
    med, disp, n = ratio.median(axis=1), ratio.std(axis=1), ratio.notna().sum(axis=1)
    base = float(med.median())

    _titre("3.", "jours ou tout le parc est a terre")
    hs = (med < SEUIL_PARC_HS * base) & (disp < SEUIL_DISPERSION) & (n >= 20)
    parc_hs = list(jours[hs.fillna(False)])
    print("   mediane de reference du ratio : %.3f" % base)
    for d in parc_hs:
        print("   %s  ratio %.3f  dispersion %.3f  irradiance %.2f"
              % (d.date(), med[d], disp[d], irr_s[d]))
    if len(parc_hs) > 1:
        ec = np.diff([d.toordinal() for d in parc_hs])
        print("   ecarts entre ces jours : %s -> %s"
              % (list(ec), "NON consecutifs" if (ec > 1).any() else "consecutifs"))

    _titre("4.", "arrets prolonges d'une modalite")
    arrets = {}
    for m in sorted(carte["modalite"].unique()):
        sm = [s for s in piv.columns if carte.loc[s, "modalite"] == m]
        spec = piv[sm].sum(axis=1, min_count=1) / kwp[sm].sum()
        normale = spec.median()
        bas = (spec < SEUIL_MODALITE_HS * normale).fillna(False)
        # suites d'au moins DUREE_MIN_ARRET jours
        grp = (bas != bas.shift()).cumsum()
        for _, idx in bas[bas].groupby(grp[bas]):
            if len(idx) >= DUREE_MIN_ARRET:
                arrets.setdefault(m, []).extend(list(idx.index))
                print("   %s : %d jours, du %s au %s"
                      % (m, len(idx), idx.index[0].date(), idx.index[-1].date()))
    if not arrets:
        print("   aucun")

    _titre("5.", "onduleurs chroniquement bas")
    medj = piv.div(kwp, axis=1).median(axis=1)
    idx = piv.div(kwp, axis=1).div(medj, axis=0)
    faibles = []
    for s in piv.columns:
        if carte.loc[s, "etat"] != "ok":
            continue
        v = idx[s].dropna()
        v = v[v > 0]
        if len(v) < MIN_JOURS_FAIBLE:
            continue
        if v.median() < SEUIL_FAIBLE:
            faibles.append(s)
            print("   %s  %s n°%s  indice median %.2f  (%d jours)"
                  % (s, carte.loc[s, "modalite"], carte.loc[s, "num"],
                     v.median(), len(v)))
    if not faibles:
        print("   aucun")
    return vides, parc_hs, arrets, faibles


def reconstruire(inv, carte, irr, vides, parc_hs, arrets, faibles, actives):
    """Parc complet, modalite par modalite, avec comblement par l'irradiance."""
    jours, piv, kwp = _matrices(inv, carte)
    irr_s = irr.set_index("date")["ghi_kWh_m2"].reindex(jours)

    # ── invalider ce qui ne doit pas peser
    #
    # ⚠ PIEGE : les 21 onduleurs morts depuis le 18/02 REPORTENT 0,00 kWh dans
    # Solarman. Ils sont donc « presents » au sens de notnull() et tirent la
    # modalite vers le bas au lieu d'etre remplaces par leurs voisins. On les
    # traite comme absents, comme le fait le pipeline de reference (kWh > 0,05).
    invalide = piv.le(SEUIL_MUET).fillna(False)
    if 5 in actives:
        for s in faibles:
            invalide[s] = True                       # remplace par ses voisins
    if 3 in actives:
        invalide.loc[[d for d in parc_hs if d in invalide.index], :] = True
    if 4 in actives:
        for m, ds in arrets.items():
            sm = [s for s in piv.columns if carte.loc[s, "modalite"] == m]
            invalide.loc[[d for d in ds if d in invalide.index], sm] = True
    if 2 in actives:
        invalide.loc[[d for d in vides if d in invalide.index], :] = True
    piv = piv.mask(invalide)

    # ── par modalite : voisins presents -> kWc absent ; sinon a combler
    #
    # ⚠ REGLE D'EXTRAPOLATION (correction 4b). Remplacer les absents par leurs
    # voisins n'a de sens que s'il reste assez de voisins. Du 28/03 au 15/04/2026,
    # S1 n'a plus qu'UN a TROIS onduleurs sur quatorze qui reportent : extrapoler
    # 11,06 kWc a partir de 0,79 kWc revient a multiplier par 14, et le resultat
    # oscille entre 17 et 37 kWh sans aucun lien avec l'irradiance. On exige donc
    # qu'au moins PART_KWC_MIN de la puissance de la modalite reporte ; en dessous,
    # le jour est comble par k x irradiance comme s'il n'y avait pas de mesure.
    parts, a_combler = {}, {}
    trop_peu = {}
    for m in sorted(carte["modalite"].unique()):
        sm = [s for s in piv.columns if carte.loc[s, "modalite"] == m]
        bloc, k_m = piv[sm], kwp[sm]
        present = bloc.notna()
        kwc_present = present.mul(k_m, axis=1).sum(axis=1)
        maigre = kwc_present < PART_KWC_MIN * k_m.sum()
        trop_peu[m] = list(kwc_present.index[maigre])
        serie = bloc.sum(axis=1, min_count=1)
        # extrapolation aux kWc absents, au prorata de ce que produisent les presents
        plein = serie * (k_m.sum() / kwc_present.replace(0, np.nan))
        plein[maigre] = np.nan                    # trop peu de temoins : on ne devine pas
        parts[m] = plein
        a_combler[m] = plein.isna()
    prod = pd.DataFrame(parts)

    _titre("4b.", "modalites a trop peu d'onduleurs reportant (< %.0f %% du kWc)"
           % (100 * PART_KWC_MIN))
    for m, ds in trop_peu.items():
        if not ds:
            continue
        ds = sorted(ds)
        blocs, debut, prec = [], ds[0], ds[0]
        for d in ds[1:]:
            if (d - prec).days > 1:
                blocs.append((debut, prec)); debut = d
            prec = d
        blocs.append((debut, prec))
        for a, b in blocs:
            n = (b - a).days + 1
            print("   %s : %d jour(s), du %s au %s" % (m, n, a.date(), b.date()))
    if not any(trop_peu.values()):
        print("   aucune")

    # ── k par modalite, sur les seuls jours VALIDES, puis comblement
    _titre("k", "pente productible <-> irradiance, sur les jours valides")
    for m in prod.columns:
        ok = prod[m].notna() & irr_s.notna() & (irr_s > 0) & (prod[m] > 0)
        x, y = irr_s[ok].values, prod[m][ok].values
        k_m = float((x * y).sum() / (x * x).sum())
        n_comble = int((a_combler[m] & irr_s.notna()).sum())
        prod.loc[a_combler[m], m] = k_m * irr_s[a_combler[m]]
        print("   %s : k = %6.2f kWh par kWh/m2  (%d jours valides, %d combles)"
              % (m, k_m, ok.sum(), n_comble))

    total = prod.sum(axis=1, min_count=1)
    total = total[total.notna()]
    out = pd.DataFrame({"date": total.index, "prod_kWh": total.values})
    return out, prod


def main():
    # OPTION A, retenue le 26/09/2026 : les corrections 1 a 4 seulement.
    # La correction 5 (relever les onduleurs chroniquement bas) est un
    # CONTREFACTUEL, pas une correction de mesure : ces onduleurs produisent
    # reellement moins, et les retirer du parc reel n'est pas justifiable pour
    # un denominateur d'ACV. Elle reste disponible en scenario : --avec 5.
    actives = {1, 2, 3, 4}
    for i, a in enumerate(sys.argv):
        if a == "--sans" and i + 1 < len(sys.argv):
            actives.discard(int(sys.argv[i + 1]))
        if a == "--avec" and i + 1 < len(sys.argv):
            actives.add(int(sys.argv[i + 1]))
    os.makedirs(SORTIE, exist_ok=True)
    c = ref.CONFIG
    print("=" * 68)
    print(" PRODUCTIBLE CORRIGE — corrections actives : %s"
          % ", ".join(str(i) for i in sorted(actives)))
    print("=" * 68)

    inv, carte, irr, tel = charger(c)
    kwc = float(carte["kwp_inverter"].sum())
    inv_brut = inv.copy()
    if 1 in actives:
        inv = correction_1_troncature(inv, tel)

    vides, parc_hs, arrets, faibles = detecter(inv, carte, irr)
    plant, par_mod = reconstruire(inv, carte, irr, vides, parc_hs, arrets,
                                  faibles, actives)

    _titre("=", "bilan annuel")
    reg, _ = ref.regression(plant, irr, "FSU1-corrige")
    k = reg["k_origine"]
    mensuel = ref.mensualiser_prod(plant)
    irr_m = ref.irradiance_mensuelle(irr)
    # ⚠ Un mois incomplet ne doit pas etre pris pour un mois mesure. Le seuil de
    # reference (0,80) laisse passer avril 2026, dont l'export Solarman s'arrete
    # le 26 : 26 jours sur 30 comptes comme un mois entier, soit -13 % sur ce
    # mois. A 0,95, avril est estime par l'irradiance comme les mois manquants.
    bilan = ref.bilan_annuel(mensuel, irr_m, k, c["months_to_extend"],
                             min_coverage=0.95)
    total = float(bilan["prod_retenu"].sum())

    print("\n  kWc installe                 : %.2f" % kwc)
    print("  productible annuel           : %.0f kWh" % total)
    print("  rendement specifique         : %.0f kWh/kWc/an" % (total / kwc))
    print("  PR (ref. WS, 1857 kWh/m2/an) : %.3f" % (total / kwc / 1857))
    print("  PR (ref. FSU1, 1471)         : %.3f" % (total / kwc / 1471))
    print("\n  reference publiee            : 40489 kWh · 1025 kWh/kWc · PR 0,552")
    print("  ecart                        : %+.1f %%" % (100 * (total / 40489 - 1)))

    bilan.to_csv(os.path.join(SORTIE, "bilan_annuel_corrige.csv"), index=False)
    mensuel.to_csv(os.path.join(SORTIE, "productible_mensuel_corrige.csv"), index=False)
    plant.to_csv(os.path.join(SORTIE, "productible_journalier_corrige.csv"), index=False)
    par_mod.to_csv(os.path.join(SORTIE, "productible_par_modalite.csv"))
    print("\n  sorties -> %s" % SORTIE)
    print("\n" + bilan.to_string(index=False))
    return total


if __name__ == "__main__":
    main()
