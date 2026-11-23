import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()
cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]

if "actif" in cols and "serieux" not in cols:
    cur.execute("ALTER TABLE artistes RENAME COLUMN actif TO serieux")

conn.commit()
conn.close()
print("✅ Colonne renommée en 'serieux'")
