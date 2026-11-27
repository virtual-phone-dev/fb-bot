import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

# 1. Créer la colonne surnom si elle n'existe pas encore
cols = [c for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "surnom" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN surnom TEXT DEFAULT ''")

# 2. Mettre le nom comme surnom par défaut pour ceux qui n'en ont pas encore
cur.execute("UPDATE artistes SET surnom = nom WHERE surnom IS NULL OR surnom = ''")

# 3. Mettre à jour tes surnoms personnalisés
surnoms_connus = {
    "maxime-fresh": "maxime",
    "leb-k": "leb",
}
for art_id, sur in surnoms_connus.items():
    cur.execute("UPDATE artistes SET surnom = ? WHERE id = ?", (sur, art_id))
    if cur.rowcount == 0:
        print(f"⚠️ ID '{art_id}' introuvable dans artistes.")
    else:
        print(f"✅ Surnom mis à jour : {art_id} -> '{sur}'")

conn.commit()
conn.close()
