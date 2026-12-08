
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
page_code = "bm"
date_mois = "25-11-2026"
simulation = 1          # 1 = simulation (affiche sans modifier) | 0 = modifie vraiment la BD
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

artistes = cur.execute("""
    SELECT id, nom, mois FROM artistes
    WHERE page_code = ?
    ORDER BY rowid ASC
""", (page_code,)).fetchall()

if not artistes:
    conn.close()
    raise SystemExit(f"ℹ️ Aucun artiste trouvé sur la page '{page_code}'.")

a_modifier = [a for a in artistes if a[2] != date_mois]

print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {page_code} | Nouvelle date (mois) : {date_mois}")
print(f"👥 Total artistes sur '{page_code}' : {len(artistes)} ({len(a_modifier)} à mettre à jour)\n")

for i, (art_id, nom, ancien_mois) in enumerate(a_modifier, start=1):
    print(f"   {i}. {nom} ({art_id}) : '{ancien_mois or ''}' -> '{date_mois}'")

if not simulation:
    cur.execute(
        "UPDATE artistes SET mois = ? WHERE page_code = ?",
        (date_mois, page_code),
    )
    conn.commit()
    print(f"\n✅ {len(a_modifier)} artiste(s) modifié(s) (total sur '{page_code}' : {cur.rowcount} avec mois = '{date_mois}').")
else:
    print(f"\n🧪 Simulation : rien modifié. Passe simulation = 0 pour mettre à jour {len(a_modifier)} artiste(s).")

conn.close()
