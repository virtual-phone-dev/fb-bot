import os
import sqlite3

DB_PATH = "bm.db"
PAGE_CODE = "bm"
FICHIER_SORTIE = "bilan_photos_stars.txt"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

resultats = cur.execute("""
    SELECT a.id, a.nom, a.surnom, a.lien_fb, COALESCE(a.femme, 0) AS est_femme, COUNT(p.id) AS nb_photos
    FROM artistes a
    LEFT JOIN photos_stars p ON p.artiste_id = a.id
    WHERE a.page_code = ?
      AND a.ancien = 1
      AND a.serieux = 1
    GROUP BY a.id, a.nom, a.surnom, a.lien_fb, a.femme
    ORDER BY nb_photos ASC, a.nom ASC
""", (PAGE_CODE,)).fetchall()

nb_total = len(resultats)
nb_zero_photo = sum(1 for r in resultats if r[5] == 0)
nb_femmes = sum(1 for r in resultats if r[4] == 1)

lignes = [
    f"📊 Bilan des photos dans 'photos_stars' ({nb_total} artistes ancien=1, serieux=1) :",
    f"   - Artistes avec 0 photo : {nb_zero_photo}",
    f"   - Femmes dans la liste  : {nb_femmes}\n"
]

for art_id, nom, surnom, lien_fb, est_femme, nb_photos in resultats:
    badge_femme = " [FEMME]" if est_femme == 1 else ""
    lignes.append(f"[{nb_photos} photo(s)]  {nom}{badge_femme} (id: {art_id} | surnom: {surnom})")
    if lien_fb:
        lignes.append(f"              {lien_fb}")
    lignes.append("")

contenu = "\n".join(lignes)

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write(contenu)

conn.close()
print(f"✅ Bilan enregistré dans '{FICHIER_SORTIE}' !")
os.startfile(FICHIER_SORTIE)
