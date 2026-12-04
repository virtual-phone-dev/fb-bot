import sqlite3

DB_PATH = "bm.db"
page_code = "bmbj"    # la page à vérifier

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

noms = [r[0] for r in cur.execute("""
    SELECT nom FROM artistes
    WHERE page_code = ? AND serieux = 1 AND ancien = 0 AND mois IS NULL
    ORDER BY rowid ASC
""", (page_code,)).fetchall()]

print(f"🆕 {len(noms)} nouveau(x) non publié(s) sur '{page_code}'\n")
for i, nom in enumerate(noms, start=1):
    print(f"{i}. {nom}")

conn.close()