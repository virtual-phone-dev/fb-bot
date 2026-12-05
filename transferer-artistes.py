
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
page_depart = "bm"
pages_cibles = ["bmbj", "bmcg", "bmfr", "bmmg"]   # remplies dans cet ordre
limite_fideles = 50
simulation = False          # True = affiche sans rien modifier
# ======================================================

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()


def nb_fideles(page):
    return cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1", (page,)
    ).fetchone()[0]


def tables_liees():
    """Autres tables avec page_code ET artiste_id (ex: photos_stars) : elles suivent l'artiste."""
    resultat = []
    for (t,) in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        if t == "artistes":
            continue
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
        if "page_code" in cols and "artiste_id" in cols:
            resultat.append(t)
    return resultat


def fmt(nom, total_pub):
    return f"{nom} (publié {total_pub} fois)"


existantes = {r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()}
if page_depart not in existantes:
    conn.close()
    raise SystemExit(f"❌ La page de départ '{page_depart}' n'existe pas dans la table pages.")

cibles = [p for p in pages_cibles if p != page_depart and p in existantes]
for p in pages_cibles:
    if p not in existantes:
        print(f"⚠️ Page '{p}' absente de la table pages : ignorée.")

print(f"{'🧪 SIMULATION - ' if simulation else ''}Départ : {page_depart}\n")

places = {}
for p in cibles:
    n = nb_fideles(p)
    places[p] = max(0, limite_fideles - n)
    print(f"📄 {p} : {n}/{limite_fideles} fidèles -> {places[p]} place(s)")

# Fidèles classés : les plus publiés d'abord, et à égalité les plus anciens d'abord.
# Les 50 premiers restent, la suite (les moins publiés / les plus récents) part.
fideles = cur.execute("""
    SELECT a.id, a.nom, COALESCE(SUM(c.nb_fois_publie), 0) AS total_pub
    FROM artistes a
    LEFT JOIN contenus c ON c.artiste_id = a.id
    WHERE a.page_code = ? AND a.serieux = 1 AND a.ancien = 1
    GROUP BY a.id
    ORDER BY total_pub DESC, a.rowid ASC
""", (page_depart,)).fetchall()
print(f"\n👥 '{page_depart}' : {len(fideles)}/{limite_fideles} fidèles")

restent = fideles[:limite_fideles]
a_transferer = fideles[limite_fideles:]

if restent:
    print(f"\n✅ Les {len(restent)} fidèles qui restent sur '{page_depart}' :")
    print("   " + ", ".join(fmt(nom, total_pub) for _, nom, total_pub in restent))

if not a_transferer:
    conn.close()
    raise SystemExit("\n✅ Pas de débordement, rien à transférer.")

print(f"\n⚠️ Débordement de {len(a_transferer)} fidèle(s) : les moins publiés partent.\n")

autres_tables = tables_liees()
non_transferes = []
transferes = 0

for art_id, nom, total_pub in a_transferer:
    cible = next((p for p in cibles if places[p] > 0), None)
    if cible is None:
        non_transferes.append((art_id, nom, total_pub))
        continue

    places[cible] -= 1

    if not simulation:
        cur.execute("UPDATE artistes SET page_code = ? WHERE id = ?", (cible, art_id))
        for t in autres_tables:
            cur.execute(f"UPDATE {t} SET page_code = ? WHERE artiste_id = ?", (cible, art_id))

    transferes += 1
    print(f"➡️ {fmt(nom, total_pub)} : {page_depart} -> {cible}")

if not simulation:
    conn.commit()

print(f"\n🎉 {transferes} artiste(s) {'qui seraient transférés' if simulation else 'transférés'}.")

if non_transferes:
    print(f"\n🛑 {len(non_transferes)} artiste(s) NON transféré(s) : toutes les pages cibles ont déjà {limite_fideles} fidèles.")
    for art_id, nom, total_pub in non_transferes:
        print(f"   - {fmt(nom, total_pub)} reste sur {page_depart}")

conn.close()
