import shutil
import sqlite3

DB_PATH = "bm.db"
DATE_DEPART = "01-12-2026"

shutil.copy(DB_PATH, "bm_backup_avant_mois.db")
print("💾 Sauvegarde : bm_backup_avant_mois.db")

conn = sqlite3.connect(DB_PATH)
cols = [c[1] for c in conn.execute("PRAGMA table_info(artistes)")]

if "mois" not in cols:
    conn.execute("ALTER TABLE artistes ADD COLUMN mois TEXT")
    print("✅ Colonne 'mois' créée")

nb = conn.execute("UPDATE artistes SET mois = ?", (DATE_DEPART,)).rowcount
conn.commit()
print(f"✅ {nb} artiste(s) -> mois = {DATE_DEPART}")

if "dernier_jour_publier" in cols:
    try:
        conn.execute("ALTER TABLE artistes DROP COLUMN dernier_jour_publier")
        conn.commit()
        print("✅ Colonne dernier_jour_publier supprimée")
    except sqlite3.OperationalError as e:
        print("⚠️ Suppression impossible :", e)

conn.close()