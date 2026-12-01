import re
import sqlite3

DB_PATH = "bm.db"
FICHIER_LISTE = "serieux.txt"
PAGE_CODE = "bm"

with open(FICHIER_LISTE, "r", encoding="utf-8") as f:
    lignes = [l.strip() for l in f.readlines() if l.strip()]

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

mis_a_jour = 0
for ligne in lignes:
    # Ignorer les liens Facebook
    if ligne.startswith("http"):
        continue

    # Nettoyer le "--" à la fin s'il existe (ex: "marc --" -> "marc")
    nom_propre = re.sub(r"\s*--+\s*$", "", ligne).strip()
    art_id = nom_propre.lower().replace(" ", "-")

    cur.execute("""
        UPDATE artistes
        SET serieux = 1, ancien = 1
        WHERE page_code = ?
          AND (LOWER(nom) = ? OR LOWER(id) = ? OR LOWER(surnom) = ?)
    """, (PAGE_CODE, nom_propre.lower(), art_id, nom_propre.lower()))

    if cur.rowcount == 0:
        print(f"⚠️ Artiste introuvable dans bm.db : '{nom_propre}'")
    else:
        mis_a_jour += cur.rowcount
        print(f"✅ {nom_propre} -> serieux = 1, ancien = 1")

conn.commit()
conn.close()
print(f"\n🎉 {mis_a_jour} artiste(s) mis à jour avec serieux = 1 et ancien = 1 !")
