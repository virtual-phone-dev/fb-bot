import argparse
import os
import sqlite3

DB_PATH = "bm.db"
PAGE_CODE = "bmfr"
MIN_PHOTOS = 3
FICHIER_SORTIE = "photos_manquantes.txt"
OUVRIR_FICHIER = True

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--page")
parser.add_argument("--min-photos", type=int)
parser.add_argument("--sortie")
parser.add_argument("--no-open", action="store_true")
args, _ = parser.parse_known_args()

if args.page:
    PAGE_CODE = args.page
if args.min_photos is not None:
    MIN_PHOTOS = args.min_photos
if args.sortie:
    FICHIER_SORTIE = args.sortie
if args.no_open:
    OUVRIR_FICHIER = False

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

manquants = cur.execute("""
    SELECT a.id, a.nom, a.surnom, a.lien_fb, COUNT(p.id) AS nb_photos
    FROM artistes a
    LEFT JOIN photos_stars p ON p.artiste_id = a.id
    WHERE a.page_code = ?
      AND a.serieux = 1
      AND a.ancien = 1
    GROUP BY a.id, a.nom, a.surnom, a.lien_fb
    HAVING COUNT(p.id) < ?
    ORDER BY nb_photos ASC, a.nom ASC
""", (PAGE_CODE, MIN_PHOTOS)).fetchall()

lignes = [f"🔍 {len(manquants)} artiste(s) fidèle(s) avec moins de {MIN_PHOTOS} photos sur '{PAGE_CODE}' :\n"]
for art_id, nom, surnom, lien_fb, nb_photos in manquants:
    lignes.append(f"- {nom} (id: {art_id} | surnom: {surnom}) {nb_photos} photo(s) ")
    #lignes.append(f"  📷 {nb_photos} photo(s) en BD")
    if lien_fb:
        lignes.append(f"  {lien_fb}")
    lignes.append("")

contenu = "\n".join(lignes)

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write(contenu)

conn.close()

if manquants:
    print(f"⚠️ {len(manquants)} fidèle(s) avec moins de {MIN_PHOTOS} photos sur '{PAGE_CODE}' -> '{FICHIER_SORTIE}' :")
    for art_id, nom, surnom, lien_fb, nb_photos in manquants:
        print(f"   - {nom} ({art_id}) : {nb_photos}/{MIN_PHOTOS} photo(s)")
else:
    print(f"✅ Tous les fidèles de '{PAGE_CODE}' ont au moins {MIN_PHOTOS} photos.")

if OUVRIR_FICHIER and hasattr(os, "startfile"):
    os.startfile(FICHIER_SORTIE)