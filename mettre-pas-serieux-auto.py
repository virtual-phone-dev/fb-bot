import argparse
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
page_code = "bmcg"      # page concernée
ancien = 2              # 1 = anciens (serieux=1, ancien=1) | 0 = nouveaux (serieux=1, ancien=0) | 2 = tous (anciens + nouveaux)
simulation = 0          # 1 = simulation (sans modifier la BD) | 0 = pas de simulation (modifie la BD)
limite_fideles = 50     # seuil pour l'affichage du compteur de fidèles
# ======================================================

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--page")
parser.add_argument("--ancien", type=int)
parser.add_argument("--simulation", type=int)
args, _ = parser.parse_known_args()

if args.page:
    page_code = args.page
if args.ancien is not None:
    ancien = args.ancien
if args.simulation is not None:
    simulation = args.simulation

if ancien not in (0, 1, 2):
    raise SystemExit("❌ 'ancien' doit valoir 1 (anciens), 0 (nouveaux) ou 2 (tous).")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")


def assurer_colonnes_likes(cur, conn):
    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    modif = False
    if "likes" not in cols:
        cur.execute("ALTER TABLE artistes ADD COLUMN likes INTEGER DEFAULT 0")
        cur.execute("UPDATE artistes SET likes = 2 WHERE serieux = 1 AND ancien = 1")
        modif = True
    if "dernier_like_date" not in cols:
        cur.execute("ALTER TABLE artistes ADD COLUMN dernier_like_date TEXT DEFAULT ''")
        modif = True
    if modif:
        conn.commit()


conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

assurer_colonnes_likes(cur, conn)

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

if ancien == 2:
    filtre_ancien = ""
    params = (page_code,)
    etiquette = "nouveaux et anciens"
    info_cible = "serieux=1, anciens + nouveaux"
else:
    filtre_ancien = "AND ancien = ?"
    params = (page_code, ancien)
    etiquette = "anciens (fidèles)" if ancien == 1 else "nouveaux"
    info_cible = f"serieux=1, ancien={ancien}"

cibles = cur.execute(f"""
    SELECT id, nom, ancien FROM artistes
    WHERE page_code = ? AND serieux = 1 {filtre_ancien}
    ORDER BY ancien DESC, rowid ASC
""", params).fetchall()

nb_fideles_avant = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
    (page_code,),
).fetchone()[0]

print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {page_code} | Cible : {etiquette} ({info_cible})")
print(f"👥 Fidèles actuels : {nb_fideles_avant}/{limite_fideles}\n")

if not cibles:
    print(f"ℹ️ Aucun artiste ({info_cible}) sur '{page_code}'.")
    conn.close()
    raise SystemExit(0)

print(f"🔄 {len(cibles)} {etiquette} à passer en pas sérieux (serieux=0, ancien=0) :\n")
for i, (art_id, nom, anc) in enumerate(cibles, start=1):
    tag = f" [{'ancien' if anc == 1 else 'nouveau'}]" if ancien == 2 else ""
    print(f"   {i}. {nom} ({art_id}){tag}")

if not simulation:
    cur.execute(f"""
        UPDATE artistes
        SET serieux = 0, ancien = 0
        WHERE page_code = ? AND serieux = 1 {filtre_ancien}
    """, params)
    conn.commit()

if simulation:
    nb_fideles_apres = 0 if ancien in (1, 2) else nb_fideles_avant
else:
    nb_fideles_apres = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
        (page_code,),
    ).fetchone()[0]

print(f"\n🎉 {len(cibles)} artiste(s) {'qui seraient passés' if simulation else 'passés'} en pas sérieux (serieux=0, ancien=0).")
print(f"👥 Fidèles sur '{page_code}' : {nb_fideles_apres}/{limite_fideles}")

conn.close()