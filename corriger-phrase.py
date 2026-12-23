import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
ANCIENNE_PHRASE = "En face de vous, vous avez l'artiste @. Donnez la ses j'aimes"
NOUVELLE_PHRASE = "En face de vous, vous avez l'artiste @. Donnez lui ses j'aimes"

simulation = 1            # 1 = simulation (affiche sans modifier) | 0 = modifie vraiment bm.db
toutes_tables = 1         # 1 = toutes les tables de phrases (pages) | 0 = seulement 'table_cible'
table_cible = "phrases"   # utilisé si toutes_tables = 0
mode_ligne = 1            # 1 = remplace aussi si la phrase exacte est une ligne d'un texte multi-lignes | 0 = texte entier exact uniquement
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 ou 0.")
if toutes_tables not in (0, 1):
    raise SystemExit("❌ 'toutes_tables' doit valoir 1 ou 0.")
if mode_ligne not in (0, 1):
    raise SystemExit("❌ 'mode_ligne' doit valoir 1 ou 0.")

anc = ANCIENNE_PHRASE.strip()
nouv = NOUVELLE_PHRASE.strip()

if not anc:
    raise SystemExit("❌ 'ANCIENNE_PHRASE' est vide.")
if anc == nouv:
    raise SystemExit("⚠️ 'ANCIENNE_PHRASE' et 'NOUVELLE_PHRASE' sont identiques !")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Détection des tables de phrases existantes
tables_existantes = {
    r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
}

if toutes_tables == 1:
    tables_a_traiter = []
    if "phrases" in tables_existantes:
        tables_a_traiter.append("phrases")
    if "pages" in tables_existantes:
        cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
        if "table_phrases" in cols_pages:
            for (tp,) in cur.execute("SELECT DISTINCT TRIM(COALESCE(table_phrases, '')) FROM pages").fetchall():
                if tp and tp in tables_existantes and tp not in tables_a_traiter:
                    tables_a_traiter.append(tp)
else:
    if table_cible not in tables_existantes:
        conn.close()
        raise SystemExit(f"❌ La table '{table_cible}' n'existe pas dans {DB_PATH}.")
    tables_a_traiter = [table_cible]

# Index des contenus -> artistes pour afficher le nom et la page
map_contenu_artiste = {}
if "contenus" in tables_existantes and "artistes" in tables_existantes:
    for cid, art_nom, art_page in cur.execute("""
        SELECT c.id, COALESCE(a.nom, c.artiste_id), COALESCE(a.page_code, '')
        FROM contenus c
        LEFT JOIN artistes a ON a.id = c.artiste_id
    """).fetchall():
        map_contenu_artiste[cid] = (art_nom, art_page)


def transformer_texte(texte):
    if texte is None:
        return None, False
    if texte.strip() == anc:
        debut = texte[: len(texte) - len(texte.lstrip())]
        fin = texte[len(texte.rstrip()):]
        return debut + nouv + fin, True
    if mode_ligne == 1 and "\n" in texte:
        modif = False
        nouvelles_lignes = []
        for ligne in texte.splitlines(keepends=True):
            fin_nl = ""
            if ligne.endswith("\r\n"):
                corps, fin_nl = ligne[:-2], "\r\n"
            elif ligne.endswith("\n"):
                corps, fin_nl = ligne[:-1], "\n"
            else:
                corps = ligne
            if corps.strip() == anc:
                debut = corps[: len(corps) - len(corps.lstrip())]
                fin = corps[len(corps.rstrip()):]
                nouvelles_lignes.append(debut + nouv + fin + fin_nl)
                modif = True
            else:
                nouvelles_lignes.append(ligne)
        if modif:
            return "".join(nouvelles_lignes), True
    return texte, False


print(f"{'🧪 SIMULATION' if simulation else '🛠️ MODIFICATION RÉELLE'} — {DB_PATH}")
print(f"🔎 Ancienne : {anc}")
print(f"➡️ Nouvelle : {nouv}")
print(f"📚 Table(s) : {', '.join(tables_a_traiter)}\n")

total_modifs = 0
total_ignores_coeur = 0
artistes_touches = set()

for tbl in tables_a_traiter:
    rows = cur.execute(f'SELECT id, texte FROM "{tbl}"').fetchall()
    modifs_tbl = []

    for pid, texte in rows:
        if not texte:
            continue
        if anc in texte and "❤️" in texte and texte.strip() != anc:
            total_ignores_coeur += 1
        nouveau_texte, change = transformer_texte(texte)
        if not change:
            continue

        cid = pid.rsplit("-ph", 1)[0] if "-ph" in pid else ""
        art_info = map_contenu_artiste.get(cid)
        if art_info:
            art_nom, art_page = art_info
            artistes_touches.add(f"{art_nom} [{art_page}]")
            etiquette = f"{art_nom} [{art_page}] ({pid})"
        else:
            etiquette = pid

        modifs_tbl.append((pid, nouveau_texte, etiquette))

    print(f"=== Table : {tbl} ({len(modifs_tbl)} phrase(s) à remplacer) ===")
    for pid, nouveau_texte, etiquette in modifs_tbl:
        print(f"  ✅ {etiquette}")
        if not simulation:
            cur.execute(f'UPDATE "{tbl}" SET texte = ? WHERE id = ?', (nouveau_texte, pid))

    total_modifs += len(modifs_tbl)
    print()

if not simulation and total_modifs > 0:
    conn.commit()

conn.close()

print("=" * 55)
print(f"📊 BILAN : {total_modifs} phrase(s) {'qui seraient remplacées' if simulation else 'remplacées'} | {len(artistes_touches)} artiste(s) concerné(s)")
if total_ignores_coeur:
    print(f"🛡️ Protégées (contenant ❤️, non touchées) : {total_ignores_coeur} phrase(s)")
if simulation and total_modifs > 0:
    print("👉 Vérifie la liste puis passe simulation = 0 pour appliquer dans bm.db.")