import sqlite3

DB_PATH = "bm.db"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]

if "jamais" in cols:
    print("ℹ️ La colonne 'jamais' existe déjà dans la table artistes.")
else:
    cur.execute("ALTER TABLE artistes ADD COLUMN jamais INTEGER NOT NULL DEFAULT 0")
    conn.commit()
    total = cur.execute("SELECT COUNT(*) FROM artistes").fetchone()[0]
    print(f"✅ Colonne 'jamais' ajoutée (valeur par défaut = 0 pour les {total} artistes).")

conn.close()