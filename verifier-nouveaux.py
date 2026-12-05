import sqlite3
from datetime import datetime

DB_PATH = "bm.db"
page_code = "bmbj"    # la page à vérifier

aujourdhui = datetime.now().strftime("%d-%m-%Y")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

noms = [r[0] for r in cur.execute("""
    SELECT nom FROM artistes
    WHERE page_code = ? AND serieux = 1 AND ancien = 0
      AND (mois IS NULL OR mois != ?)
    ORDER BY rowid ASC
""", (page_code, aujourdhui)).fetchall()]

print(f"🆕 {len(noms)} nouveau(x) non publié(s) aujourd'hui sur '{page_code}'\n")
for i, nom in enumerate(noms, start=1):
    print(f"{i}. {nom}")

conn.close()