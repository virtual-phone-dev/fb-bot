import os
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
simulation = 1    # 1 = affiche seulement | 0 = supprime vraiment de la base
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (suppression réelle).")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

contenus = cur.execute("""
    SELECT c.id, c.fichier, c.artiste_id, a.nom, a.page_code
    FROM contenus c
    LEFT JOIN artistes a ON a.id = c.artiste_id
    ORDER BY a.nom ASC, c.id ASC
""").fetchall()

tous_ids_phrases = [r[0] for r in cur.execute("SELECT id FROM phrases").fetchall()]

absents = []
for cont_id, fichier, art_id, nom, page in contenus:
    if not fichier or not os.path.isfile(fichier):
        prefixe = f"{cont_id.lower()}-ph" if cont_id else ""
        pids = [pid for pid in tous_ids_phrases if prefixe and pid and pid.lower().startswith(prefixe)]
        absents.append((cont_id, fichier, art_id, nom, page, pids))

total_phrases = sum(len(x[5]) for x in absents)

print(
    f"{'🧪 SIMULATION - ' if simulation else ''}"
    f"{len(contenus)} contenu(s) en base, {len(absents)} absent(s) du disque "
    f"({total_phrases} phrase(s) liée(s))\n"
)

for cont_id, fichier, art_id, nom, page, pids in absents:
    nom_aff = nom or art_id or "?"
    fichier_aff = fichier if fichier else "(chemin vide)"
    print(f"🗑️ {nom_aff} [{page or '?'}] ({cont_id}) : {fichier_aff} -> {len(pids)} phrase(s)")

if absents and not simulation:
    phrases_suppr = 0
    for cont_id, _, _, _, _, pids in absents:
        for pid in pids:
            cur.execute("DELETE FROM phrases WHERE id = ?", (pid,))
            phrases_suppr += cur.rowcount
        cur.execute("DELETE FROM contenus WHERE id = ?", (cont_id,))
    conn.commit()
    print(f"\n✅ {len(absents)} contenu(s) et {phrases_suppr} phrase(s) supprimé(s) de la base.")
elif absents and simulation:
    print(f"\n🧪 Simulation : rien supprimé. Passe simulation = 0 pour supprimer {len(absents)} contenu(s) et {total_phrases} phrase(s).")

# Artistes sérieux qui n'ont plus aucun contenu valide sur le disque
restants = {}
for cont_id, fichier, art_id, nom, page in contenus:
    if fichier and os.path.isfile(fichier):
        restants[art_id] = restants.get(art_id, 0) + 1

sans_contenu = cur.execute("""
    SELECT page_code, id, nom, ancien FROM artistes
    WHERE serieux = 1
    ORDER BY page_code ASC, ancien DESC, nom ASC
""").fetchall()
sans_contenu = [a for a in sans_contenu if a[1] not in restants]

if sans_contenu:
    print(f"\n📋 {len(sans_contenu)} artiste(s) sérieux sans AUCUN contenu valide :")
    for page, art_id, nom, anc in sans_contenu:
        statut = "fidèle" if anc == 1 else "nouveau"
        print(f"   - [{page}] {nom} ({art_id}, {statut})")
else:
    print("\n🏆 Tous les artistes sérieux ont au moins un contenu valide.")

conn.close()