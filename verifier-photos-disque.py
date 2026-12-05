import os
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
simulation = True     # True = affiche seulement. False = retire vraiment de la base
# ======================================================

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

photos = cur.execute("""
    SELECT p.id, p.fichier, p.artiste_id, a.nom, a.page_code
    FROM photos_stars p
    LEFT JOIN artistes a ON a.id = p.artiste_id
    ORDER BY a.nom ASC, p.id ASC
""").fetchall()

absentes = [p for p in photos if not os.path.isfile(p[1])]

print(f"{'🧪 SIMULATION - ' if simulation else ''}{len(photos)} photo(s) en base, {len(absentes)} absente(s) du disque\n")

for photo_id, fichier, art_id, nom, page in absentes:
    print(f"🗑️ {nom or art_id} [{page}] : {os.path.basename(fichier)}")

if absentes and not simulation:
    for photo_id, *_ in absentes:
        cur.execute("DELETE FROM photos_stars WHERE id = ?", (photo_id,))
    conn.commit()
    print(f"\n✅ {len(absentes)} photo(s) retirée(s) de la base.")

# Artistes fidèles qui n'ont plus aucune photo valide
restantes = {}
for photo_id, fichier, art_id, nom, page in photos:
    if os.path.isfile(fichier):
        restantes[art_id] = restantes.get(art_id, 0) + 1

sans_photo = cur.execute("""
    SELECT page_code, id, nom FROM artistes
    WHERE serieux = 1 AND ancien = 1
    ORDER BY page_code ASC, nom ASC
""").fetchall()
sans_photo = [a for a in sans_photo if a[1] not in restantes]

if sans_photo:
    print(f"\n📋 {len(sans_photo)} fidèle(s) sans AUCUNE photo valide (absents des posts Aime ta star) :")
    for page, art_id, nom in sans_photo:
        print(f"   - [{page}] {nom} ({art_id})")
else:
    print("\n🏆 Tous les fidèles ont au moins une photo valide.")

conn.close()