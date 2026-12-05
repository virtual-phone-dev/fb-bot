import sqlite3
conn = sqlite3.connect("bm.db")
cols = [c[1] for c in conn.execute("PRAGMA table_info(artistes)")]
if "revenu" not in cols:
    conn.execute("ALTER TABLE artistes ADD COLUMN revenu INTEGER DEFAULT 0")
    print("✅ Colonne revenu créée")
else:
    print("ℹ️ La colonne revenu existe déjà")
conn.commit()
conn.close()