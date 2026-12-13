"""
Analyse de sensibilité GLOBALE : indices de Sobol, pour les QUATRE configurations.

POURQUOI CE MODULE (30/11/2026)
────────────────────────────────────────────────────────────────────────────
ACG demande d'où vient la variabilité de la bande d'incertitude (§3.2). Les
SRC de `incertitude.contributions_variance` répondent déjà en partie, mais
leur lecture comme parts de variance suppose un modèle linéaire, et le R² vaut
0,94–0,95 : 5 à 6 % de la variance leur échappe. Ce n'est pas un hasard — le
productible est au DÉNOMINATEUR de l'unité fonctionnelle (g/kWh ∝ 1/P), donc
il interagit multiplicativement avec tout ce qui est au numérateur.

Les indices de Sobol n'ont pas cette limite :

    S1  (premier ordre) — part de la variance due au paramètre SEUL ;
    ST  (total)         — part due au paramètre, interactions comprises.

    1 − Σ S1 = part de la variance qui ne s'explique que par des interactions.
    ST − S1  = engagement d'un paramètre dans ces interactions.

C'est la méthode de Lacirignola et al. (2017, Sci. Total Environ. 578:268–280,
doi:10.1016/j.scitotenv.2016.10.066), du même laboratoire (O.I.E., Mines
Paris) que lca_algebraic et parasol : estimateur de Saltelli/Jansen sur un plan
quasi-aléatoire de Sobol', ici via SALib.

MÊME POLITIQUE DE TIRAGE QUE LE MONTE-CARLO — c'est le point non négociable.
────────────────────────────────────────────────────────────────────────────
`incertitude.echantillon` décide quels paramètres sont tirés (figés,
données de la configuration, relatifs, absolus). `_plan` ci-dessous reprend
EXACTEMENT cette règle, et `sobol()` vérifie que le nombre de paramètres
variables est le même (49 depuis le 30/11/2026). Sans quoi on décomposerait la
variance d'un autre modèle que celui de la figure 4.

TIRAGES APPARIÉS ENTRE CONFIGURATIONS
────────────────────────────────────────────────────────────────────────────
Le même plan uniforme U sert aux quatre configurations. Les paramètres qui
dominent la variance (productible du site, longueur du câble partagé, procédé
de fabrication des cellules) sont PHYSIQUEMENT les mêmes pour les quatre
plateformes : les tirer indépendamment, comme le fait `incertitude.echantillons`
pour la bande, est correct pour la bande d'UNE configuration, mais exagère le
recouvrement quand on COMPARE deux configurations. `comparaison_appariee`
répond donc à la question que pose le recouvrement des violons : dans quelle
proportion des tirages une configuration reste-t-elle meilleure qu'une autre ?

COÛT
────────────────────────────────────────────────────────────────────────────
Plan de Saltelli sans second ordre : N × (D + 2) évaluations. Pour D = 50 et
N = 8192 : 425 984 évaluations par configuration — l'ordre de grandeur des
500 000 tirages du Monte-Carlo, qui passent. N doit être une puissance de 2.

`diamond_wiring` (paramètre parasol) — RÉGLÉ LE 30/11/2026, figé dans
`incertitude.PARAMS_FIGES`. Le paragraphe ci-dessous garde la trace du constat.
────────────────────────────────────────────────────────────────────────────
C'est un BOOLÉEN (sciage au fil diamanté = 1, sciage à la boue SiC = 0) déclaré
par parasol avec une loi LINEAR : le Monte-Carlo le tire donc à 0 une fois sur
deux, alors que le nominal vaut 1. La moitié des tirages suppose un procédé de
sciage abandonné par l'industrie depuis la fin des années 2010. C'est le même
défaut que celui corrigé pour `duree_vie_an` le 16/09/2026 : un nominal au bord
de sa loi, qui pousse la médiane au-dessus du nominal. `sobol(..., figer=
("diamond_wiring",))` chiffre l'effet sur la bande sans rien changer au modèle.

>>> from acv_lagon import sensibilite
>>> res = sensibilite.sobol(ctx, jeux, N=8192, seed=0)
>>> sensibilite.tableau(res)
>>> sensibilite.figure_sobol(res)
>>> sensibilite.comparaison_appariee(res)
"""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import lca_algebraic as agb

from . import config, incertitude, modalites, parametres

# Nombre de paramètres variables attendu (contrôle de cohérence avec le
# Monte-Carlo de la figure 4 : 50 au run du 26/11, 49 depuis que
# `diamond_wiring` est figé dans `incertitude.PARAMS_FIGES` le 30/11).
D_ATTENDU = 49

# ── Libellés anglais pour la figure et le tableau de l'article ─────────────
LIBELLES_EN = {
    "productible_kwh_kwc_an": "Specific yield",
    "dist_cable_eau_m": "Submarine cable length",
    "profondeur_eau_m": "Water depth",
    "diamond_wiring": "Wafer sawing (diamond wire vs slurry)",
    "silicon_production_electricity_intensity": "Electricity for Si production",
    "silicon_production_heat_intensity": "Heat for Si production",
    "silicon_casting_electricity_intensity": "Electricity for Si casting",
    "manufacturing_efficiency_gains": "Wafer manufacturing efficiency gains",
    "wafer_thickness": "Wafer thickness",
    "kerf_loss": "Kerf loss",
    "sic_recycled_share": "Recycled SiC share",
    "duree_vie_onduleur_an": "Microinverter lifetime",
    "m_onduleur_kg": "Microinverter mass",
    "l_cable_module_m": "Module-to-inverter cable length",
    "m_eps_flotteurs_kg": "EPS mass (floats)",
    "m_mdpe_flotteurs_kg": "MDPE mass (floats)",
    "duree_vie_flotteurs_an": "Float lifetime",
    "m_alu_structure_kg": "Aluminium structure mass",
    "m_boulonnerie_kg": "Stainless-steel fasteners mass",
    "surface_anodisee_m2_par_kg": "Anodised area per kg of profile",
}

# ── Familles, pour la lecture d'ensemble ───────────────────────────────────
# Une famille = une question à laquelle l'incertitude renvoie. Tout paramètre
# non listé tombe dans « Other ».
FAMILLES = {
    "Site yield": ("productible_kwh_kwc_an",),
    "Export cable": ("dist_cable_eau_m", "profondeur_eau_m"),
    "PV cell manufacturing (background)": (
        "diamond_wiring", "silicon_production_electricity_intensity",
        "silicon_production_heat_intensity",
        "silicon_casting_electricity_intensity",
        "manufacturing_efficiency_gains", "wafer_thickness", "kerf_loss",
        "sic_recycled_share"),
    "Floats": ("m_eps_flotteurs_kg", "m_mdpe_flotteurs_kg",
               "duree_vie_flotteurs_an"),
    "Microinverters": ("duree_vie_onduleur_an", "m_onduleur_kg",
                       "l_cable_module_m"),
    "Aluminium structure & fasteners": ("m_alu_structure_kg",
                                        "m_boulonnerie_kg",
                                        "surface_anodisee_m2_par_kg"),
}


def libelle(nom: str) -> str:
    return LIBELLES_EN.get(nom, nom.replace("_", " "))


def famille(nom: str) -> str:
    for fam, noms in FAMILLES.items():
        if nom in noms:
            return fam
    return "Other"


# ══════════════════════════════════════════════════════════════════════════
# 1. Quels paramètres varient — la règle d'`incertitude.echantillon`
# ══════════════════════════════════════════════════════════════════════════
def _plan(valeurs, figer=()):
    """Sépare fixes et variables, EXACTEMENT comme `incertitude.echantillon`.

    Returns
    -------
    fixes : {nom: valeur}
    variables : {nom: (param, échelle)} — échelle ≠ 1 pour les paramètres
        relatifs, recentrés sur la valeur de la configuration.

    `figer` : paramètres supplémentaires tenus à leur valeur nominale (valeur
    de la configuration si elle la renseigne, sinon défaut du registre). Sert
    à tester une variante de politique de tirage, pas à la changer en douce.
    """
    from lca_algebraic.params import DistributionType

    registre = agb.all_params()
    inconnus = [n for n in figer if n not in registre]
    if inconnus:
        raise KeyError(f"Paramètres à figer absents du registre : {inconnus}")

    fixes, variables = {}, {}
    for nom, param in registre.items():
        if (nom in parametres.SCENARIOS
                or nom in incertitude.PARAMS_FIGES
                or nom in figer
                or getattr(param, "distrib", None) == DistributionType.FIXED):
            fixes[nom] = valeurs.get(nom, param.default)
            continue
        if (nom in valeurs
                and nom not in incertitude.PARAMS_RELATIFS
                and nom not in incertitude.PARAMS_ECHANTILLONNES):
            fixes[nom] = valeurs[nom]
            continue
        echelle = 1.0
        if nom in incertitude.PARAMS_RELATIFS and nom in valeurs:
            defaut = float(param.default)
            if defaut == 0:
                raise ValueError(f"« {nom} » relatif avec un défaut nul.")
            echelle = float(valeurs[nom]) / defaut
        variables[nom] = (param, echelle)

    for nom, valeur in valeurs.items():
        fixes.setdefault(nom, valeur)
    return fixes, variables


def _plan_uniforme(noms, N, seed):
    """Plan de Saltelli (Sobol' brouillé) sur [0, 1]^D, sans second ordre."""
    from SALib.sample import sobol as sobol_sample

    probleme = {"num_vars": len(noms), "names": list(noms),
                "bounds": [[0.0, 1.0]] * len(noms)}
    try:
        U = sobol_sample.sample(probleme, N, calc_second_order=False,
                                scramble=True, seed=seed)
    except TypeError:                       # SALib < 1.4.6 : pas de `seed`
        np.random.seed(seed)
        U = sobol_sample.sample(probleme, N, calc_second_order=False)
    # Les lois normales tronquées passent par une fonction quantile : on évite
    # les bords exacts 0 et 1, qui donneraient ±∞ si la troncature était lâche.
    return probleme, np.clip(U, 1e-9, 1.0 - 1e-9)


# ══════════════════════════════════════════════════════════════════════════
# 2. Le calcul
# ══════════════════════════════════════════════════════════════════════════
def sobol(ctx, jeux, N=8192, seed=0, methode=None, figer=(),
          num_resamples=200, verbeux=True) -> dict:
    """Indices de Sobol S1 et ST des quatre configurations, en tirages appariés.

    Returns
    -------
    dict avec :
      "indices"  : DataFrame long (code, parametre, S1, S1_conf, ST, ST_conf)
      "bande"    : DataFrame — p5/p50/p95, CV, ± % sur les 2N tirages A∪B
                   (contrôle : doit retrouver la bande de la figure 4 à
                   l'échantillonnage près, sauf si `figer` est utilisé)
      "y_ab"     : {code: tableau (2N,) des g/kWh sur A∪B}, appariés entre
                   configurations — pour `comparaison_appariee`
      "nominal"  : {code: g/kWh déterministe}
      attributs : N, D, seed, figer, methode
    """
    from SALib.analyze import sobol as sobol_analyse
    from . import systeme

    methode = methode or config.GWP
    if N & (N - 1):
        raise ValueError(f"N = {N} doit être une puissance de 2 (plan de Sobol').")

    plans = {lib: _plan(val, figer) for lib, val in jeux.items()}
    noms = sorted(set().union(*(set(v) for _, v in plans.values())))
    D = len(noms)
    if not figer and D != D_ATTENDU and verbeux:
        print(f"  ⚠ {D} paramètres variables, {D_ATTENDU} attendus : le "
              f"Monte-Carlo de la figure 4 n'a peut-être pas tiré le même "
              f"ensemble. Vérifie avant de citer les indices.")
    probleme, U = _plan_uniforme(noms, N, seed)
    bloc = D + 2
    lignes_ab = np.r_[np.arange(N) * bloc, np.arange(N) * bloc + bloc - 1]

    lignes, bandes, y_ab, nominaux = [], [], {}, {}
    for libelle_cfg, valeurs in jeux.items():
        code = modalites.DONNEES.get(libelle_cfg, {}).get("code", libelle_cfg)
        fixes, variables = plans[libelle_cfg]
        if verbeux:
            n_eval = f"{len(U):,}".replace(",", "\u202f")
            print(f"Sobol : {code} — {D} paramètres, N = {N}, "
                  f"{n_eval} évaluations")

        tirages = dict(fixes)
        for j, nom in enumerate(noms):
            if nom in variables:
                param, echelle = variables[nom]
                x = np.asarray(param.rand(U[:, j]), dtype=float) * echelle
                tirages[nom] = x.tolist()

        Y = agb.compute_impacts(ctx.systeme, [methode],
                                functional_unit=ctx.energie, **tirages)
        y = np.asarray(Y.iloc[:, 0], dtype=float) * 1000.0      # g/kWh
        if len(y) != len(U):
            raise RuntimeError(f"{len(y)} résultats pour {len(U)} tirages.")

        res = sobol_analyse.analyze(probleme, y, calc_second_order=False,
                                    num_resamples=num_resamples,
                                    conf_level=0.95, print_to_console=False,
                                    seed=seed)
        for j, nom in enumerate(noms):
            lignes.append({
                "code": code, "parametre": nom, "libelle": libelle(nom),
                "famille": famille(nom),
                "S1": float(res["S1"][j]), "S1_conf": float(res["S1_conf"][j]),
                "ST": float(res["ST"][j]), "ST_conf": float(res["ST_conf"][j]),
            })

        nominal = systeme.gwp_g(ctx, **{**valeurs,
                                        **{n: fixes[n] for n in figer}})
        yab = y[lignes_ab]
        p5, p50, p95 = np.percentile(yab, [5, 50, 95])
        bandes.append({
            "code": code, "nominal g/kWh": nominal, "p5": p5, "p50": p50,
            "p95": p95, "± %": (p95 - p5) / 2.0 / nominal * 100.0,
            "CV %": yab.std(ddof=1) / yab.mean() * 100.0,
            "médiane vs nominal %": (p50 / nominal - 1.0) * 100.0,
            "Σ S1": float(np.sum(res["S1"])),
        })
        y_ab[code], nominaux[code] = yab, nominal

    indices = pd.DataFrame(lignes)
    bande = pd.DataFrame(bandes)
    if verbeux:
        for _, b in bande.iterrows():
            print(f"  {b['code']:8s} nominal {b['nominal g/kWh']:5.1f} g | "
                  f"[{b['p5']:.1f} ; {b['p95']:.1f}] ±{b['± %']:.0f} % | "
                  f"CV {b['CV %']:.1f} % | médiane {b['médiane vs nominal %']:+.1f} % "
                  f"| Σ S1 = {b['Σ S1']:.2f} "
                  f"(interactions ≈ {max(0.0, 1 - b['Σ S1']) * 100:.0f} %)")
    return {"indices": indices, "bande": bande, "y_ab": y_ab,
            "nominal": nominaux, "N": N, "D": D, "seed": seed,
            "figer": tuple(figer), "methode": methode}


# ══════════════════════════════════════════════════════════════════════════
# 3. Lecture
# ══════════════════════════════════════════════════════════════════════════
def tableau(res, n_parametres=10, indice="ST") -> pd.DataFrame:
    """Tableau large S1 / ST par configuration, trié sur la moyenne de `indice`.

    Les indices sont en %, arrondis à l'entier — un indice de Sobol à 0,4 %
    près n'a pas de sens au vu des intervalles de confiance (colonne `± conf`,
    le maximum sur les quatre configurations).
    """
    ind = res["indices"]
    codes = list(dict.fromkeys(ind["code"]))
    large = ind.pivot(index="parametre", columns="code", values=["S1", "ST"])
    conf = ind.groupby("parametre")[["S1_conf", "ST_conf"]].max()

    tab = pd.DataFrame(index=large.index)
    tab["Parameter"] = [libelle(n) for n in tab.index]
    tab["Family"] = [famille(n) for n in tab.index]
    for code in codes:
        tab[f"S1 {code}"] = large[("S1", code)] * 100.0
    for code in codes:
        tab[f"ST {code}"] = large[("ST", code)] * 100.0
    tab["± conf (ST)"] = conf["ST_conf"] * 100.0
    tab["moyenne"] = tab[[f"{indice} {c}" for c in codes]].mean(axis=1)
    tab = tab.sort_values("moyenne", ascending=False)
    if n_parametres:
        tab = tab.head(int(n_parametres))
    return tab.drop(columns="moyenne").round(1)


def par_famille(res) -> pd.DataFrame:
    """S1 cumulé par famille, en %, par configuration.

    On somme les S1, pas les ST : les S1 sont additifs (chaque terme de
    variance n'y est compté qu'une fois), les ST ne le sont pas (une
    interaction est comptée dans le ST de chacun de ses membres). Le reste à
    100 % est la ligne « Interactions ».
    """
    ind = res["indices"]
    tab = (ind.groupby(["famille", "code"])["S1"].sum().unstack("code") * 100.0)
    tab.loc["Interactions (1 − Σ S1)"] = 100.0 - tab.sum(axis=0)
    ordre = tab.drop(index="Interactions (1 − Σ S1)").mean(axis=1) \
               .sort_values(ascending=False).index.tolist()
    return tab.loc[ordre + ["Interactions (1 − Σ S1)"]].round(1)


def comparaison_appariee(res, paires=None) -> pd.DataFrame:
    """Probabilité qu'une configuration émette moins qu'une autre.

    Calculée sur les 2N tirages APPARIÉS (mêmes valeurs de productible, de
    câble, de procédé de fabrication pour les deux plateformes). À comparer à
    la lecture « les violons se recouvrent » de la figure 4, qui suppose
    implicitement des tirages indépendants.

    Par défaut : les paires voisines dans le classement déterministe, plus
    l'écart opaque / semi-transparent à même taux d'occultation.
    """
    y, nominal = res["y_ab"], res["nominal"]
    codes = sorted(nominal, key=nominal.get)
    if paires is None:
        paires = list(zip(codes[:-1], codes[1:]))
        for a, b in (("SH81-UV", "SH81"), ("SH51", "SH51-UV")):
            if a in y and b in y and (a, b) not in paires:
                paires.append((a, b))

    rng = np.random.default_rng(res["seed"])
    lignes = []
    for a, b in paires:
        ecart = (y[a] / y[b] - 1.0) * 100.0
        # Référence « indépendante » : on casse l'appariement par permutation.
        ecart_indep = (y[a] / rng.permutation(y[b]) - 1.0) * 100.0
        lignes.append({
            "A": a, "B": b,
            "écart nominal %": (nominal[a] / nominal[b] - 1.0) * 100.0,
            "écart p5 %": np.percentile(ecart, 5),
            "écart p50 %": np.percentile(ecart, 50),
            "écart p95 %": np.percentile(ecart, 95),
            "P(A < B) apparié": float(np.mean(ecart < 0)),
            "P(A < B) si indépendants": float(np.mean(ecart_indep < 0)),
        })
    return pd.DataFrame(lignes).round(3)


def figure_sobol(res, n_parametres=10, titre=None):
    """Indices totaux (barres) et de premier ordre (repères noirs), 4 configs.

    Barre = ST, repère vertical = S1, moustache = intervalle de confiance à
    95 % de ST (bootstrap). L'écart entre le repère et le bout de la barre est
    la part d'interactions — visible d'un coup d'œil sur le productible.
    """
    ind = res["indices"]
    codes = list(dict.fromkeys(ind["code"]))
    ordre = (ind.groupby("parametre")["ST"].mean()
             .nlargest(int(n_parametres)).index.tolist())[::-1]
    y0 = np.arange(len(ordre))
    h = 0.8 / len(codes)

    fig, ax = plt.subplots(figsize=(10.5, 0.55 * len(ordre) + 1.8))
    for rang, code in enumerate(codes):
        part = ind[ind["code"] == code].set_index("parametre").loc[ordre]
        # Première configuration EN HAUT de chaque groupe, comme dans la légende.
        yy = y0 + ((len(codes) - 1) / 2 - rang) * h
        ax.barh(yy, part["ST"] * 100, height=h * 0.92,
                color=config.COULEURS.get(code, "#808080"), label=code,
                xerr=part["ST_conf"] * 100,
                error_kw={"elinewidth": 0.7, "capsize": 1.5,
                          "ecolor": "#555555"})
        ax.vlines(part["S1"] * 100, yy - h * 0.42, yy + h * 0.42,
                  color="#111111", lw=1.4, zorder=4)

    ax.set_yticks(y0)
    ax.set_yticklabels([libelle(n) for n in ordre], fontsize=10)
    ax.set_xlabel("Sobol index (% of output variance)", fontsize=10.5)
    ax.set_xlim(left=0)
    poignees, etiquettes = ax.get_legend_handles_labels()
    from matplotlib.lines import Line2D
    poignees.append(Line2D([0], [0], color="#111111", lw=1.4))
    etiquettes.append("First-order index S1")
    ax.legend(poignees, etiquettes, fontsize=9, loc="lower right",
              title="Bar = total index ST", title_fontsize=9)
    if titre or config.TITRES_FIGURES:
        ax.set_title(titre or "Global sensitivity analysis — Sobol indices "
                     f"(N = {res['N']}, D = {res['D']})")
    ax.grid(axis="x", ls=":", alpha=0.5)
    ax.set_axisbelow(True)
    for cote in ("top", "right"):
        ax.spines[cote].set_visible(False)
    plt.tight_layout()
    return fig


def convergence(ctx, jeux, tailles=(1024, 2048, 4096, 8192), seed=0,
                n_parametres=5, **kw) -> pd.DataFrame:
    """ST des principaux paramètres selon N — à lancer UNE fois pour justifier
    le N retenu dans les Methods (les indices doivent être stables à ±1 point).
    """
    lignes = []
    for N in tailles:
        res = sobol(ctx, jeux, N=N, seed=seed, verbeux=False, **kw)
        top = res["indices"].groupby("parametre")["ST"].mean()
        for nom, st in top.nlargest(n_parametres).items():
            lignes.append({"N": N, "parametre": nom, "ST moyen %": st * 100})
    return (pd.DataFrame(lignes)
            .pivot(index="parametre", columns="N", values="ST moyen %").round(1))


# ══════════════════════════════════════════════════════════════════════════
# 4. La table des lois, telle que le Monte-Carlo la tire (annexe S3, Table S3.1)
# ══════════════════════════════════════════════════════════════════════════
def tableau_lois(ctx, jeux, configuration=None, fichier=None) -> pd.DataFrame:
    """Tous les paramètres du registre, avec leur STATUT dans le tirage.

    Écrite le 01/12/2026 pour l'annexe S3 : la Table S3.1 listait les
    paramètres DÉCLARÉS (dont dix figés au tirage) et pas ceux de parasol
    réellement tirés (épaisseur de wafer, kerf…). Celle-ci part de la même
    règle que le Monte-Carlo (`_plan`), donc elle ne peut pas diverger de lui.

    statut : « drawn » (tiré), « drawn, rescaled » (relatif, recentré sur la
    configuration), « fixed » (PARAMS_FIGES ou FIXED), « scenario »,
    « configuration data » (renseigné par la configuration, tenu pour mesure).

    >>> t = sensibilite.tableau_lois(ctx, jeux, fichier="lois_S3.xlsx")
    """
    from lca_algebraic.params import DistributionType

    if configuration is None:
        configuration = next(l for l in jeux
                             if modalites.DONNEES.get(l, {}).get("code") == "SH51")
    valeurs = jeux[configuration]
    _, variables = _plan(valeurs)
    lignes = []
    for nom, param in agb.all_params().items():
        distrib = getattr(param, "distrib", None)
        loi = str(getattr(distrib, "value", distrib)) if distrib is not None else ""
        if nom in variables:
            _, echelle = variables[nom]
            statut = "drawn, rescaled" if echelle != 1.0 else "drawn"
        elif nom in parametres.SCENARIOS:
            statut, echelle = "scenario", 1.0
        elif (nom in incertitude.PARAMS_FIGES
              or distrib == DistributionType.FIXED):
            statut, echelle = "fixed", 1.0
        else:
            statut, echelle = "configuration data", 1.0

        def _num(x):
            try:
                return float(x) * echelle
            except (TypeError, ValueError):
                return None

        nominal = valeurs.get(nom, getattr(param, "default", None))
        try:
            nominal = float(nominal)
        except (TypeError, ValueError):
            pass
        lignes.append({
            "parametre": nom, "statut": statut, "loi": loi,
            "nominal": nominal,
            "min": _num(getattr(param, "min", None)),
            "max": _num(getattr(param, "max", None)),
            "std": _num(getattr(param, "std", None)),
            "unite": getattr(param, "unit", None),
            "description": getattr(param, "description", None),
        })
    tab = (pd.DataFrame(lignes)
           .sort_values(["statut", "parametre"]).reset_index(drop=True))
    n_tires = tab["statut"].str.startswith("drawn").sum()
    print(f"  {configuration} : {n_tires} paramètres tirés, "
          f"{(tab['statut'] == 'fixed').sum()} figés, "
          f"{(tab['statut'] == 'scenario').sum()} scénarios, "
          f"{(tab['statut'] == 'configuration data').sum()} données de configuration")
    if fichier:
        tab.to_excel(fichier, index=False)
        print(f"  écrit : {fichier}")
    return tab
