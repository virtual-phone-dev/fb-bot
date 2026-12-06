
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
page_code = "bmbj"      # page concernée
ancien = 0            # 1 = anciens (serieux=1, ancien=1) | 0 = nouveaux (serieux=1, ancien=0)
simulation = 0       # 1 = simulation (sans modifier la BD) | 0 = pas de simulation (modifie la BD)
limite_fideles = 50     # seuil pour l'affichage du compteur de fidèles
# ======================================================

if ancien not in (0, 1):
    raise SystemExit("❌ 'ancien' doit valoir 1 (anciens) ou 0 (nouveaux).")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

cibles = cur.execute("""
    SELECT id, nom FROM artistes
    WHERE page_code = ? AND serieux = 1 AND ancien = ?
    ORDER BY rowid ASC
""", (page_code, ancien)).fetchall()

nb_fideles_avant = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
    (page_code,),
).fetchone()[0]

etiquette = "anciens (fidèles)" if ancien == 1 else "nouveaux"

print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {page_code} | Cible : {etiquette} (serieux=1, ancien={ancien})")
print(f"👥 Fidèles actuels : {nb_fideles_avant}/{limite_fideles}\n")

if not cibles:
    conn.close()
    raise SystemExit(f"ℹ️ Aucun artiste avec serieux=1 et ancien={ancien} sur '{page_code}'.")

print(f"🔄 {len(cibles)} {etiquette} à passer en pas sérieux (serieux=0, ancien=0) :\n")
for i, (art_id, nom) in enumerate(cibles, start=1):
    print(f"   {i}. {nom} ({art_id})")

if not simulation:
    cur.execute("""
        UPDATE artistes
        SET serieux = 0, ancien = 0
        WHERE page_code = ? AND serieux = 1 AND ancien = ?
    """, (page_code, ancien))
    conn.commit()

if simulation:
    nb_fideles_apres = 0 if ancien == 1 else nb_fideles_avant
else:
    nb_fideles_apres = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
        (page_code,),
    ).fetchone()[0]

print(f"\n🎉 {len(cibles)} artiste(s) {'qui seraient passés' if simulation else 'passés'} en pas sérieux (serieux=0, ancien=0).")
print(f"👥 Fidèles sur '{page_code}' : {nb_fideles_apres}/{limite_fideles}")

conn.close()