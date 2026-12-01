import os
import sqlite3

DB_PATH = "bm.db"
PAGE_CODE = "bm"
FICHIER_SORTIE = "anciens_serieux.txt"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# 1. Ceux de bm qui ont serieux = 1 et ancien = 0 -> passent à ancien = 1
cur.execute("""
    UPDATE artistes
    SET ancien = 1
    WHERE page_code = ?
      AND serieux = 1
      AND ancien = 0
""", (PAGE_CODE,))
nb_promus = cur.rowcount

# 2. Ceux de bm qui ont serieux = 0 et ancien = 1 -> passent à ancien = 0
cur.execute("""
    UPDATE artistes
    SET ancien = 0
    WHERE page_code = ?
      AND serieux = 0
      AND ancien = 1
""", (PAGE_CODE,))
nb_retrogrades = cur.rowcount

conn.commit()

# 3. Récupérer tous les anciens sérieux (ancien = 1 et serieux = 1) de bm
anciens_serieux = cur.execute("""
    SELECT nom, lien_fb
    FROM artistes
    WHERE page_code = ?
      AND ancien = 1
      AND serieux = 1
    ORDER BY rowid ASC
""", (PAGE_CODE,)).fetchall()

conn.close()

print(f"✅ Mise à jour terminée sur '{PAGE_CODE}' :")
print(f"   - serieux=1, ancien=0 -> ancien=1 : {nb_promus} artiste(s) promus")
print(f"   - serieux=0, ancien=1 -> ancien=0 : {nb_retrogrades} artiste(s) retrogradés")
print(f"📋 {len(anciens_serieux)} artistes sérieux")

# 4. Écrire au format nom + lien et ouvrir dans le Bloc-notes Windows
lignes = []
for nom, lien_fb in anciens_serieux:
    lignes.append(nom)
    if lien_fb:
        lignes.append(lien_fb)
    lignes.append("")

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write("\n".join(lignes))

os.startfile(FICHIER_SORTIE)
