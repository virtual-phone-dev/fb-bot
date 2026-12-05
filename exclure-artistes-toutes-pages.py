import sqlite3

DB_PATH = "bm.db"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

total = cur.execute("SELECT COUNT(*) FROM artistes").fetchone()[0]
fideles = cur.execute("SELECT COUNT(*) FROM artistes WHERE serieux = 1 AND ancien = 1").fetchone()[0]
nouveaux = cur.execute("SELECT COUNT(*) FROM artistes WHERE serieux = 1 AND ancien = 0").fetchone()[0]

print(f"⚠️ {total} artiste(s) en base, toutes pages confondues :")
print(f"   - {fideles} fidèle(s) (serieux=1, ancien=1)")
print(f"   - {nouveaux} nouveau(x) (serieux=1, ancien=0)")
print("\nTous vont passer à serieux = 0 et ancien = 0.")

if input("\nTape OUI pour confirmer : ").strip().upper() != "OUI":
    conn.close()
    raise SystemExit("❌ Annulé, rien n'a été modifié.")

nb = cur.execute("UPDATE artistes SET serieux = 0, ancien = 0").rowcount
conn.commit()
conn.close()

print(f"\n🚫 {nb} artiste(s) passé(s) à serieux = 0, ancien = 0.")