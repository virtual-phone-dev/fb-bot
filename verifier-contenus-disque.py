import os
import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
simulation = 1    # 1 = affiche seulement | 0 = supprime vraiment de la base
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (suppression réelle).")


def tables_phrases_existantes(cur):
    tables = [
        r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    ]
    cibles = []
    if "phrases" in tables:
        cibles.append("phrases")
    for t in sorted(tables):
        if t.startswith("p_") and t not in cibles:
            cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
            if "id" in cols and "texte" in cols:
                cibles.append(t)

    cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
    if "table_phrases" in cols_pages:
        for (tbl,) in cur.execute(
            "SELECT DISTINCT table_phrases FROM pages WHERE table_phrases IS NOT NULL AND table_phrases != ''"
        ).fetchall():
            if tbl in tables and tbl not in cibles:
                cibles.append(tbl)
    return cibles


conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols_artistes = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_dernier_ct = "dernier_contenu_id" in cols_artistes

tables_ph = tables_phrases_existantes(cur)
print(f"📚 Tables de phrases vérifiées : {', '.join(tables_ph)}\n")

contenus = cur.execute("""
    SELECT c.id, c.fichier, c.artiste_id, a.nom, a.page_code
    FROM contenus c
    LEFT JOIN artistes a ON a.id = c.artiste_id
    ORDER BY a.nom ASC, c.id ASC
""").fetchall()

ids_phrases_par_table = {
    tbl: [r[0] for r in cur.execute(f'SELECT id FROM "{tbl}"').fetchall()]
    for tbl in tables_ph
}

absents = []
for cont_id, fichier, art_id, nom, page in contenus:
    if not fichier or not os.path.isfile(fichier):
        prefixe = f"{cont_id.lower()}-ph" if cont_id else ""
        pids_par_table = {}
        for tbl, tous_ids in ids_phrases_par_table.items():
            trouves = [pid for pid in tous_ids if prefixe and pid and pid.lower().startswith(prefixe)]
            if trouves:
                pids_par_table[tbl] = trouves
        absents.append((cont_id, fichier, art_id, nom, page, pids_par_table))

total_phrases = sum(
    len(pids)
    for _, _, _, _, _, pids_par_table in absents
    for pids in pids_par_table.values()
)

print(
    f"{'🧪 SIMULATION - ' if simulation else ''}"
    f"{len(contenus)} contenu(s) en base, {len(absents)} absent(s) du disque "
    f"({total_phrases} phrase(s) liée(s))\n"
)

for cont_id, fichier, art_id, nom, page, pids_par_table in absents:
    nom_aff = nom or art_id or "?"
    fichier_aff = fichier if fichier else "(chemin vide)"
    nb_ph = sum(len(v) for v in pids_par_table.values())
    detail = ", ".join(f"{tbl}: {len(v)}" for tbl, v in pids_par_table.items())
    info_detail = f" ({detail})" if detail else ""
    print(f"🗑️ {nom_aff} [{page or '?'}] ({cont_id}) : {fichier_aff} -> {nb_ph} phrase(s){info_detail}")

if absents and not simulation:
    phrases_suppr = 0
    for cont_id, _, _, _, _, pids_par_table in absents:
        for tbl, pids in pids_par_table.items():
            for pid in pids:
                cur.execute(f'DELETE FROM "{tbl}" WHERE id = ?', (pid,))
                phrases_suppr += cur.rowcount
        cur.execute("DELETE FROM contenus WHERE id = ?", (cont_id,))
        if a_dernier_ct:
            cur.execute("UPDATE artistes SET dernier_contenu_id = '' WHERE dernier_contenu_id = ?", (cont_id,))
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