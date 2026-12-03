import sqlite3

DB_PATH = "bm.db"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "mois" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN mois TEXT DEFAULT NULL")
    conn.commit()
    print("✅ Colonne 'mois' ajoutée avec succès à la table 'artistes' !")
else:
    print("⏭️ La colonne 'mois' existe déjà.")

conn.close()
