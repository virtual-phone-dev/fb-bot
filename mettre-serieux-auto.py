import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
page_code = "bmcg"        # page dont tu veux passer les nouveaux en fidèles
simulation = 0         # 1 = simulation (sans modifier la BD) | 0 = pas de simulation (modifie la BD)
limite_fideles = 50     # seuil d'alerte pour le plafond de 50 fidèles
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

nouveaux = cur.execute("""
    SELECT id, nom FROM artistes
    WHERE page_code = ? AND serieux = 1 AND ancien = 0
    ORDER BY rowid ASC
""", (page_code,)).fetchall()

nb_fideles_avant = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
    (page_code,),
).fetchone()[0]

print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {page_code}")
print(f"👥 Fidèles actuels : {nb_fideles_avant}/{limite_fideles}\n")

if not nouveaux:
    conn.close()
    raise SystemExit(f"ℹ️ Aucun artiste avec serieux=1 et ancien=0 sur '{page_code}'.")

print(f"🔄 {len(nouveaux)} artiste(s) à passer en fidèles (serieux=1, ancien=1) :\n")
for i, (art_id, nom) in enumerate(nouveaux, start=1):
    print(f"   {i}. {nom} ({art_id})")

if not simulation:
    cur.execute("""
        UPDATE artistes
        SET serieux = 1, ancien = 1
        WHERE page_code = ? AND serieux = 1 AND ancien = 0
    """, (page_code,))
    conn.commit()

nb_fideles_apres = nb_fideles_avant + len(nouveaux) if simulation else cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
    (page_code,),
).fetchone()[0]

print(f"\n🎉 {len(nouveaux)} artiste(s) {'qui seraient passés' if simulation else 'passés'} en fidèles (serieux=1, ancien=1).")
print(f"👥 Fidèles sur '{page_code}' : {nb_fideles_apres}/{limite_fideles}")

if nb_fideles_apres > limite_fideles:
    print(f"⚠️ Attention : '{page_code}' dépasse {limite_fideles} fidèles (+{nb_fideles_apres - limite_fideles}).")

conn.close()
