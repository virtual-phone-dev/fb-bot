
import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

# 1. Créer la colonne ancien (par défaut à 0) si elle n'existe pas encore
cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "ancien" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN ancien INTEGER DEFAULT 0")

# 2. Mettre ancien = 1 uniquement aux artistes de 'bm' qui ont serieux = 1
cur.execute("""
    UPDATE artistes
    SET ancien = 1
    WHERE page_code = 'bm' AND serieux = 1
""")

conn.commit()
print(f"✅ Colonne 'ancien' prête ! {cur.rowcount} artiste(s) sérieux de 'bm' ont reçu ancien = 1.")
conn.close()
