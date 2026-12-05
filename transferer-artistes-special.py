import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_LISTE = "transferer-artistes-special.txt"

# ======================= CONFIG =======================
page_cible = "bmcg"       # la page où les artistes de la liste vont (leur page_code devient celui-ci)
simulation = False        # True = affiche sans rien modifier
# ======================================================

MOTIF_BILAN = re.compile(
    r"^(?:\[\d+\s*contenu\(s\)\]\s*)?(.+?)\s*\(\s*(?:(?:ancien|nouveau)\s*\|\s*)?id\s*:\s*(.+?)\s*\|\s*surnom\s*:\s*(.*?)\s*\)\s*$",
    re.IGNORECASE,
)
MOTIF_LIGNE_RESUME = re.compile(r"^-\s*Artistes avec\b.*:\s*\d+\s*$", re.IGNORECASE)


def nettoyer_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def cle_lien(url):
    """Identifie un profil Facebook, peu importe la fin du lien (/reels, &sk=photos...)."""
    if not url:
        return None
    m = re.search(r"[?&]id=(\d+)", url)
    if m:
        return "id:" + m.group(1)
    m = re.match(r"https?://(?:www\.|m\.|web\.)?(?:facebook|fb)\.com/([^/?#]+)", url.strip(), re.IGNORECASE)
    if m and m.group(1).lower() != "profile.php":
        return "u:" + m.group(1).lower()
    return None


def lire_entrees(lignes):
    entrees, orphelins = [], []
    dernier = None
    for ligne in lignes:
        # Ignore l'en-tête du bilan
        if ligne.startswith("📊") or MOTIF_LIGNE_RESUME.match(ligne):
            continue

        if ligne.startswith("http"):
            if dernier is None:
                orphelins.append(ligne)
            elif not dernier["lien"]:
                dernier["lien"] = ligne          # le 1er lien suffit
            continue

        # Format bilan : [2 contenu(s)] nom (ancien | id: x | surnom: y)
        m = MOTIF_BILAN.match(ligne)
        if m:
            dernier = {
                "nom": m.group(1).strip(),
                "id": m.group(2).strip(),
                "surnom": m.group(3).strip(),
                "lien": "",
            }
            entrees.append(dernier)
            continue

        # Format simple ou séparé par des virgules
        morceaux = [re.sub(r"\s*--+\s*$", "", x).strip() for x in ligne.split(",")]
        for nom in (x for x in morceaux if x):
            dernier = {"nom": nom, "id": "", "surnom": "", "lien": ""}
            entrees.append(dernier)

    return entrees, orphelins


def tables_liees(cur):
    """Autres tables avec page_code ET artiste_id (ex: photos_stars) : elles suivent l'artiste."""
    resultat = []
    for (t,) in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        if t == "artistes":
            continue
        cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
        if "page_code" in cols and "artiste_id" in cols:
            resultat.append(t)
    return resultat


with open(FICHIER_LISTE, "r", encoding="utf-8-sig") as f:
    lignes = [l.strip() for l in f.readlines() if l.strip()]

entrees, orphelins = lire_entrees(lignes)

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_cible,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page cible '{page_cible}' n'existe pas dans la table pages.")

# Index des liens enregistrés : clé du profil -> ids des artistes
liens_bd = {}
for r in cur.execute("SELECT id, lien_fb FROM artistes WHERE lien_fb IS NOT NULL AND lien_fb != ''").fetchall():
    k = cle_lien(r["lien_fb"])
    if k:
        liens_bd.setdefault(k, []).append(r["id"])


def trouver(e):
    if e["id"]:
        rows = cur.execute("SELECT * FROM artistes WHERE LOWER(id) = ?", (e["id"].lower(),)).fetchall()
        if rows:
            return rows, "id"

    propre = nettoyer_texte(e["nom"])
    slug = propre.replace(" ", "-")
    cond = "LOWER(id) = ? OR LOWER(nom) = ?"
    params = [slug, propre]
    if a_surnom:
        cond += " OR LOWER(surnom) = ?"
        params.append(propre)
    rows = cur.execute(f"SELECT * FROM artistes WHERE {cond}", params).fetchall()
    if rows:
        return rows, "nom"

    if e["surnom"] and a_surnom:
        rows = cur.execute(
            "SELECT * FROM artistes WHERE LOWER(surnom) = ?",
            (nettoyer_texte(e["surnom"]),),
        ).fetchall()
        if rows:
            return rows, "surnom"

    k = cle_lien(e["lien"])
    if k and k in liens_bd:
        ids = liens_bd[k]
        rows = cur.execute(
            f"SELECT * FROM artistes WHERE id IN ({','.join('?' * len(ids))})", ids
        ).fetchall()
        return rows, "lien"
    return [], None


autres_tables = tables_liees(cur)

transferes = []
deja_sur_cible = []
introuvables = []
incoherences = []
deja_faits = set()

for e in entrees:
    nom = e["nom"]
    rows, par = trouver(e)

    if not rows:
        introuvables.append(nom)
        continue

    if len(rows) > 1:
        liste = ", ".join(f"{r['nom']} ({r['id']}) [{r['page_code']}]" for r in rows)
        incoherences.append(f"'{nom}' correspond à {len(rows)} artistes : {liste}. Rien modifié.")
        continue

    art = rows[0]
    art_id = art["id"]

    if art_id in deja_faits:
        incoherences.append(f"'{nom}' apparaît 2 fois dans la liste (même artiste : {art['nom']}).")
        continue
    deja_faits.add(art_id)

    if par == "lien":
        incoherences.append(f"'{nom}' retrouvé seulement par son lien : c'est '{art['nom']}' ({art_id}) en base. Vérifie le nom.")

    cle = cle_lien(e["lien"])
    if cle and art["lien_fb"]:
        cle_bd = cle_lien(art["lien_fb"])
        if cle_bd and cle_bd != cle:
            incoherences.append(f"'{nom}' : le lien du fichier ne correspond pas à celui en base ({art['lien_fb']}). Rien modifié.")
            continue

    if art["page_code"] == page_cible:
        deja_sur_cible.append(f"{art['nom']} ({art_id})")
        continue

    if not simulation:
        cur.execute("UPDATE artistes SET page_code = ? WHERE id = ?", (page_cible, art_id))
        for t in autres_tables:
            cur.execute(f'UPDATE "{t}" SET page_code = ? WHERE artiste_id = ?', (page_cible, art_id))

    transferes.append(f"{art['nom']} ({art_id}) : {art['page_code']} -> {page_cible}")

for l in orphelins:
    incoherences.append(f"Lien sans nom au-dessus : {l}")

if not simulation:
    conn.commit()

nb_fideles = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1", (page_cible,)
).fetchone()[0]
conn.close()

# ============================ RAPPORT ============================
print(f"{'🧪 SIMULATION - ' if simulation else ''}Page cible : {page_cible}\n")

print(f"🚚 {len(transferes)} artiste(s) {'qui seraient transférés' if simulation else 'transférés'} :")
for t in transferes:
    print(f"  ➡️ {t}")

if deja_sur_cible:
    print(f"\nℹ️ {len(deja_sur_cible)} déjà sur '{page_cible}' (rien à faire) :")
    for d in deja_sur_cible:
        print(f"  - {d}")

if introuvables:
    print(f"\n🔎 {len(introuvables)} INTROUVABLE(S) dans la base :")
    for n in introuvables:
        print(f"  - {n}")

if incoherences:
    print(f"\n⚠️ {len(incoherences)} incohérence(s) à vérifier :")
    for i in incoherences:
        print(f"  - {i}")

note = " (avant application, simulation)" if simulation else ""
print(f"\n👥 Fidèles sur '{page_cible}' : {nb_fideles}{note}")