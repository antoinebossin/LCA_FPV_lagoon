# -*- coding: utf-8 -*-
"""Branche le poste « Chantier » dans le paquet acv_lagon.

À LANCER DEPUIS LE DOSSIER acv_lagon/, APRÈS y avoir déposé chantier.py :

    python brancher_chantier.py

Le script est IDEMPOTENT et PRUDENT : il sauvegarde chaque fichier touché en
`*.avant_chantier2`, vérifie que chaque ancre est présente une seule fois, et
s'arrête net sans rien écrire si l'une manque. Relancé une seconde fois, il
détecte que le branchement est déjà fait et ne touche à rien.

Ce qu'il modifie :
  * config.py     — « Chantier » dans PHASES, à la place de la note de retrait
  * systeme.py    — import, construction du poste, échange dans le système
  * parametres.py — dist_montage_m, dist_demontage_m, diesel_manoeuvre_l
  * resultats.py  — une couleur pour le poste dans COULEURS_POSTES
  * transport.py  — la note de retrait d'août 2026 renvoie vers chantier.py
"""
import io
import os
import shutil
import sys

DOSSIER = os.path.dirname(os.path.abspath(__file__))
if not os.path.exists(os.path.join(DOSSIER, "config.py")):
    sys.exit("✗ Lance ce script DEPUIS le dossier acv_lagon/ "
             "(config.py introuvable ici).")
if not os.path.exists(os.path.join(DOSSIER, "chantier.py")):
    sys.exit("✗ chantier.py manque dans ce dossier. Dépose-le d'abord.")


def lire(nom):
    return io.open(os.path.join(DOSSIER, nom), encoding="utf-8").read()


MODIFS = {}          # nom de fichier -> contenu final


def poser(nom, texte, ancre, remplacement):
    """Remplace `ancre` par `remplacement`, en exigeant une occurrence unique."""
    n = texte.count(ancre)
    if n == 0:
        sys.exit(f"✗ {nom} : ancre introuvable, rien n'a été écrit.\n"
                 f"   Ancre attendue :\n   {ancre[:120]}...")
    if n > 1:
        sys.exit(f"✗ {nom} : ancre trouvée {n} fois, trop ambigu pour écrire.")
    return texte.replace(ancre, remplacement, 1)


# ══ Déjà branché ? ════════════════════════════════════════════════════════
if '"Chantier",' in lire("config.py") and "chantier" in lire("systeme.py"):
    print("Le poste « Chantier » est déjà branché. Rien à faire.")
    sys.exit(0)

# ══ 1. config.py : la phase ═══════════════════════════════════════════════
s = lire("config.py")
s = poser("config.py", s,
          '''    "Transport",
    # « Chantier » retiré en août 2026 : remorquage à la petite embarcation,
    # sans commune mesure avec le prorata d'un chantier de 570 kWc.
    "FinDeVie",''',
          '''    "Transport",
    "Chantier",       # montage sur le lagon + démontage en fin de vie.
                      # REMIS le 05/10/2026, après retrait en août 2026 : ce
                      # n'est plus le prorata d'un chantier terrestre de
                      # 570 kWc mais le geste réel, quelques centaines de
                      # mètres de bateau, sur le dataset de la maintenance.
                      # Le motif est la COMPLÉTUDE de la frontière, pas le
                      # chiffre — cf. le docstring de chantier.py.
    "FinDeVie",''')
MODIFS["config.py"] = s

# ══ 2. systeme.py : import, poste, échange ════════════════════════════════
s = lire("systeme.py")
s = poser("systeme.py", s,
          "               onduleurs, panneaux, parametres, repeteurs, structure, transport)",
          "               onduleurs, panneaux, parametres, repeteurs, structure,\n"
          "               transport)\nfrom . import chantier")
s = poser("systeme.py", s,
          '''    ctx.postes["Transport"] = transport.construire(ctx)
    # (le poste « Chantier » a été retiré — cf. la note en fin de transport.py)''',
          '''    ctx.postes["Transport"] = transport.construire(ctx)
    ctx.postes["Chantier"] = chantier.construire(ctx)''')
s = poser("systeme.py", s,
          '''            ctx.postes["Transport"]: 1.0,
            ctx.postes["FinDeVie"]: 1.0,''',
          '''            ctx.postes["Transport"]: 1.0,
            ctx.postes["Chantier"]: 1.0,
            ctx.postes["FinDeVie"]: 1.0,''')
MODIFS["systeme.py"] = s

# ══ 3. parametres.py : les trois paramètres ═══════════════════════════════
s = lire("parametres.py")
s = poser("parametres.py", s,
          '''    # ── Chantier ──────────────────────────────────────────────────────────
    # `diesel_chantier_mj` a été SUPPRIMÉ avec le poste « Chantier » (août
    # 2026). Cf. la note en fin de `transport.py` : les plateformes ont été
    # remorquées à la petite embarcation, pas installées au engin de chantier.''',
          '''    # ── Chantier ──────────────────────────────────────────────────────────
    # Poste REMIS le 05/10/2026. L'ancien `diesel_chantier_mj` (prorata d'un
    # chantier terrestre de 570 kWc) reste supprimé : ce qui est compté ici est
    # le geste réel, du bateau, sur le dataset de la maintenance.
    p.dist_montage_m = _f(
        ctx, "dist_montage_m", 500.0, 300.0, 2000.0, "m",
        "Chantier — distance parcourue par le bateau pour mettre UNE "
        "plateforme en place (rive -> site). 500 m = la configuration de "
        "Raiatea ; la borne haute couvre un site plus éloigné du passage")
    p.dist_demontage_m = _f(
        ctx, "dist_demontage_m", 500.0, 300.0, 2000.0, "m",
        "Chantier — idem au démontage, en fin de vie. Paramètre DISTINCT du "
        "montage : un démontage se fait rarement dans les mêmes conditions "
        "qu'une pose")
    # ⚠ C'EST CE PARAMÈTRE QUI PORTE LE POSTE, PAS LA DISTANCE.
    # Le transit ne décrit pas le chantier : positionner la plateforme, mouiller
    # quatre ancres, tendre les élastiques et vérifier en plongée prend des
    # heures de moteur SANS parcourir de distance. Laisser ce paramètre à 0
    # revient à ne compter que le trajet — une borne inférieure d'un facteur
    # ~1000. Une demi-journée de vedette par opération vaut ~80 L pour les deux,
    # soit ~1 g CO2-eq/kWh (~1,4 % du total). Cf. chantier.expliquer().
    p.diesel_manoeuvre_l = _f(
        ctx, "diesel_manoeuvre_l", 10.0, 0.0, 40.0, "L",
        "Chantier — gazole brûlé EN STATION PAR OPÉRATION (manœuvre, "
        "mouillage des ancres, plongée), que la distance ne capture pas. "
        "Compté deux fois : une pose, une dépose")''')
MODIFS["parametres.py"] = s

# ══ 4. resultats.py : la couleur du poste ═════════════════════════════════
s = lire("resultats.py")
s = poser("resultats.py", s,
          '''    "Repeteurs": "#EE99AA",     # rose''',
          '''    "Repeteurs": "#EE99AA",     # rose
    "Chantier": "#997700",      # brun — opération nautique, voisine du gazole
                                # de la maintenance sans se confondre avec''')
MODIFS["resultats.py"] = s

# ══ 5. transport.py : la note de retrait pointe vers le nouveau poste ═════
s = lire("transport.py")
s = poser("transport.py", s,
          '''# ── Poste « Chantier » : RETIRÉ du modèle (août 2026) ──────────────────────''',
          '''# ── Poste « Chantier » : RETIRÉ en août 2026, REMIS le 05/10/2026 ──────────
#
# ⚠ LIRE `chantier.py`. Le poste existe de nouveau, mais PAS sous la forme
# critiquée ci-dessous : le prorata du chantier terrestre reste abandonné, et
# ce qui est compté est le geste réel — quelques centaines de mètres de bateau,
# sur le même dataset que la maintenance, exactement ce que le dernier
# paragraphe de cette note recommandait. Le motif du retour est la complétude
# de la frontière du système, pas un changement d'ordre de grandeur.
#
# ── Ce qui suit est la note de retrait d'août 2026, conservée ──────────────''')
MODIFS["transport.py"] = s

# ══ Écriture ══════════════════════════════════════════════════════════════
for nom, contenu in MODIFS.items():
    chemin = os.path.join(DOSSIER, nom)
    sauvegarde = chemin + ".avant_chantier2"
    if not os.path.exists(sauvegarde):
        shutil.copy2(chemin, sauvegarde)
    io.open(chemin, "w", encoding="utf-8").write(contenu)
    print(f"  {nom:16s} modifié (sauvegarde {nom}.avant_chantier2)")

# ══ Contrôle de syntaxe ═══════════════════════════════════════════════════
import ast
for nom in list(MODIFS) + ["chantier.py"]:
    ast.parse(lire(nom))
print("\n✓ Poste « Chantier » branché, syntaxe vérifiée sur tous les fichiers.")
print("  Reconstruis le modèle, puis : acv_lagon.chantier.expliquer()")
