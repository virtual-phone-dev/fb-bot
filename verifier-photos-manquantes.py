import os
import sqlite3

FICHIER_SORTIE = "photos_manquantes.txt"

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

manquants = cur.execute("""
    SELECT id, nom, surnom, lien_fb
    FROM artistes
    WHERE page_code = 'bmbj'
      AND serieux = 1
      AND ancien = 1
      AND id NOT IN (SELECT DISTINCT artiste_id FROM photos_stars)
    ORDER BY nom ASC
""").fetchall()

lignes = [f"🔍 {len(manquants)} artiste(s) fidèle(s) sans photo dans 'photos_stars' :\n"]
for art_id, nom, surnom, lien_fb in manquants:
    lignes.append(f"- {nom} (id: {art_id} | surnom: {surnom})")
    lignes.append(f"  {lien_fb}\n")

contenu = "\n".join(lignes)

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write(contenu)

conn.close()
print(f"✅ Liste enregistrée dans '{FICHIER_SORTIE}' ({len(manquants)} artiste(s)) !")
os.startfile(FICHIER_SORTIE)  # Ouvre automatiquement le fichier dans le Bloc-notes Windows
