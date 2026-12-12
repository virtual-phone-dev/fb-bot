import argparse
import os
import sqlite3
from datetime import datetime

DB_PATH = "bm.db"
PAGE_CODE = "bmfr"
FICHIER_SORTIE = "bilan-contenus-non-publier.txt"

# Configuration du filtre :
# 0 = uniquement les nouveaux (serieux = 1, ancien = 0)
# 1 = uniquement les anciens fidèles (serieux = 1, ancien = 1)
# 2 = tous (serieux = 1, anciens + nouveaux)
FILTRE_ANCIEN = 0

# 0 = artistes NON publiés aujourd'hui
# 1 = artistes DÉJÀ publiés aujourd'hui
deja_publier = 1

OUVRIR_FICHIER = True

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--page")
parser.add_argument("--sortie")
parser.add_argument("--ancien", type=int)
parser.add_argument("--deja-publier", type=int)
parser.add_argument("--no-open", action="store_true")
args, _ = parser.parse_known_args()

if args.page:
    PAGE_CODE = args.page
if args.sortie:
    FICHIER_SORTIE = args.sortie
if args.ancien is not None:
    FILTRE_ANCIEN = args.ancien
if args.deja_publier is not None:
    deja_publier = args.deja_publier
if args.no_open:
    OUVRIR_FICHIER = False

if deja_publier not in (0, 1):
    raise SystemExit("❌ 'deja_publier' doit valoir 0 (non publiés) ou 1 (déjà publiés).")

aujourdhui = datetime.now().strftime("%d-%m-%Y")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

if FILTRE_ANCIEN == 1:
    condition_ancien = "AND a.ancien = 1"
    label_filtre = "serieux=1, ancien=1"
elif FILTRE_ANCIEN == 0:
    condition_ancien = "AND a.ancien = 0"
    label_filtre = "serieux=1, ancien=0"
else:
    condition_ancien = ""
    label_filtre = "serieux=1 (anciens + nouveaux)"

if deja_publier == 1:
    condition_pub = "AND a.mois = ?"
    label_pub = "DÉJÀ PUBLIÉ(S)"
    label_console = "déjà publié(s)"
else:
    condition_pub = "AND (a.mois IS NULL OR a.mois != ?)"
    label_pub = "NON PUBLIÉ(S)"
    label_console = "non publié(s)"

resultats = cur.execute(f"""
    SELECT a.id, a.nom, a.surnom, a.lien_fb, COALESCE(a.ancien, 0) AS est_ancien, COUNT(c.id) AS nb_contenus
    FROM artistes a
    LEFT JOIN contenus c ON c.artiste_id = a.id
    WHERE a.page_code = ?
      AND a.serieux = 1
      {condition_ancien}
      {condition_pub}
    GROUP BY a.id, a.nom, a.surnom, a.lien_fb, a.ancien
    ORDER BY nb_contenus ASC, a.nom ASC
""", (PAGE_CODE, aujourdhui)).fetchall()

nb_total = len(resultats)
nb_zero_contenu = sum(1 for r in resultats if r[5] == 0)
nb_moins_de_5 = sum(1 for r in resultats if r[5] < 5)

lignes = [
    f"📊 Bilan des contenus : {nb_total} artiste(s) {label_pub} aujourd'hui ({aujourdhui}) sur '{PAGE_CODE}' | {label_filtre}",
    f"   - Artistes avec 0 contenu         : {nb_zero_contenu}",
    f"   - Artistes avec moins de 5 vidéos : {nb_moins_de_5}\n"
]

for art_id, nom, surnom, lien_fb, est_ancien, nb_contenus in resultats:
    statut = "ancien" if est_ancien == 1 else "nouveau"
    lignes.append(f"[{nb_contenus} contenu(s)]  {nom} ({statut} | id: {art_id} | surnom: {surnom})")
    if lien_fb:
        lignes.append(f"                {lien_fb}")
    lignes.append("")

contenu = "\n".join(lignes)

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write(contenu)

conn.close()
print(f"✅ Bilan enregistré dans '{FICHIER_SORTIE}' ({nb_total} artiste(s) {label_console}) !")
if OUVRIR_FICHIER and hasattr(os, "startfile"):
    os.startfile(FICHIER_SORTIE)