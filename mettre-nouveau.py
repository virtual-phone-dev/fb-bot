import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_LISTE = "mettre-nouveau.txt"

# ======================= CONFIG =======================
page_code = "bm"        # page cible (ou None pour laisser chaque artiste sur sa page actuelle)
serieux = 1
ancien = 0
simulation = 0          # 1 = simulation (affiche sans modifier) | 0 = modifie vraiment la BD
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png", ".webp")


def nettoyer_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def sans_accents_slug(texte):
    sans_acc = "".join(
        c for c in unicodedata.normalize("NFKD", texte)
        if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", "-", sans_acc.lower()).strip("-")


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


def est_media_lien_ou_phrase(ligne):
    l_low = ligne.lower()
    if l_low.startswith("http"):
        return True
    if l_low.endswith(EXTENSIONS_OK):
        return True
    if ligne.startswith("-"):
        return True
    return False


def lire_entrees(texte_brut):
    entrees = []
    incoherences = []

    premiere_ligne = next((l.strip() for l in texte_brut.splitlines() if l.strip()), "")
    if premiere_ligne != "**":
        incoherences.append("Le fichier ne commence pas par '**' (le 1er bloc risque d'être ignoré).")

    sections = re.split(r"(?m)^\s*\*\*\s*$", texte_brut)

    for idx, sec in enumerate(sections):
        lignes = [l.strip() for l in sec.splitlines() if l.strip()]
        if not lignes:
            continue

        if idx == 0 and premiere_ligne != "**":
            nom_suspect = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
            incoherences.append(f"'{nom_suspect}' : '**' manquant au début, bloc ignoré.")
            continue

        if est_media_lien_ou_phrase(lignes[0]):
            incoherences.append(f"Section #{idx} : nom d'artiste manquant après '**' (trouvé '{lignes[0]}').")
            continue

        # Détection de la ligne 'ecriture' stylisée juste au-dessus du nom (ex: MĮSS BØY / miss boy)
        if len(lignes) >= 2 and not est_media_lien_ou_phrase(lignes[1]):
            ecriture = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
            nom = re.sub(r"\s*--+\s*$", "", lignes[1]).strip()
            debut_suite = 2
        else:
            ecriture = "0"
            nom = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
            debut_suite = 1

        lien_fb = ""
        oubli_etoiles = False
        for l in lignes[debut_suite:]:
            if l.lower().startswith("http"):
                if not lien_fb:
                    lien_fb = l
            elif l.lower().endswith(EXTENSIONS_OK) or l.startswith("-"):
                continue
            else:
                incoherences.append(
                    f"Ligne non reconnue '{l}' dans le bloc de '{nom}' (oubli probable de '**'). Bloc ignoré."
                )
                oubli_etoiles = True
                break

        if not oubli_etoiles:
            entrees.append({"nom": nom, "ecriture": ecriture, "lien": lien_fb})

    return entrees, incoherences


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


try:
    with open(FICHIER_LISTE, "r", encoding="utf-8-sig") as f:
        texte_brut = f.read()
except FileNotFoundError:
    raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_LISTE}'")

entrees, incoherences = lire_entrees(texte_brut)

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols
a_lien_fb = "lien_fb" in cols

if page_code is not None and not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

# Index des liens enregistrés : clé du profil -> ids des artistes
liens_bd = {}
if a_lien_fb:
    for r in cur.execute("SELECT id, lien_fb FROM artistes WHERE lien_fb IS NOT NULL AND lien_fb != ''").fetchall():
        k = cle_lien(r["lien_fb"])
        if k:
            liens_bd.setdefault(k, []).append(r["id"])


def trouver(e):
    propre = nettoyer_texte(e["nom"])
    slug_simple = propre.replace(" ", "-")
    slug_sans_acc = sans_accents_slug(e["nom"])

    cond = "LOWER(id) = ? OR LOWER(id) = ? OR LOWER(nom) = ?"
    params = [slug_simple, slug_sans_acc, propre]
    if a_surnom:
        cond += " OR LOWER(surnom) = ?"
        params.append(propre)

    rows = cur.execute(f"SELECT * FROM artistes WHERE {cond}", params).fetchall()
    if rows:
        return rows, "nom"

    k = cle_lien(e["lien"])
    if k and k in liens_bd:
        ids = liens_bd[k]
        rows = cur.execute(
            f"SELECT * FROM artistes WHERE id IN ({','.join('?' * len(ids))})", ids
        ).fetchall()
        return rows, "lien"

    return [], None


autres_tables = tables_liees(cur)

modifies = []
deplaces = []
deja_nouveaux = []
introuvables = []
deja_faits = set()

for e in entrees:
    nom = e["nom"]
    rows, par = trouver(e)

    if not rows:
        introuvables.append(nom)
        continue

    if len(rows) > 1:
        liste = ", ".join(f"{r['nom']} ({r['id']}) [{r['page_code']}]" for r in rows)
        incoherences.append(f"'{nom}' correspond à {len(rows)} artistes en BD : {liste}. Rien modifié.")
        continue

    art = rows[0]
    art_id = art["id"]

    if art_id in deja_faits:
        incoherences.append(f"'{nom}' apparaît 2 fois dans la liste (même artiste : {art['nom']}).")
        continue
    deja_faits.add(art_id)

    if par == "lien":
        incoherences.append(f"'{nom}' retrouvé seulement par son lien : en BD c'est '{art['nom']}' ({art_id}). Vérifie le nom.")

    cle = cle_lien(e["lien"])
    if a_lien_fb and cle and art["lien_fb"]:
        cle_bd = cle_lien(art["lien_fb"])
        if cle_bd and cle_bd != cle:
            incoherences.append(
                f"'{nom}' : le lien du fichier ne correspond pas à celui en BD ({art['lien_fb']}). Rien modifié."
            )
            continue

    if art["ancien"] == 1:
        incoherences.append(f"'{art['nom']}' ({art_id}) était fidèle (ancien=1) -> passé à nouveau (ancien=0).")

    cible_page = page_code if page_code is not None else art["page_code"]
    change_page = (art["page_code"] != cible_page)
    change_statut = (art["serieux"] != serieux or art["ancien"] != ancien)

    if not change_page and not change_statut:
        deja_nouveaux.append(f"{art['nom']} ({art_id}) [{art['page_code']}]")
        continue

    if not simulation:
        cur.execute(
            "UPDATE artistes SET page_code = ?, serieux = ?, ancien = ? WHERE id = ?",
            (cible_page, serieux, ancien, art_id),
        )
        if change_page:
            for t in autres_tables:
                cur.execute(f'UPDATE "{t}" SET page_code = ? WHERE artiste_id = ?', (cible_page, art_id))
        if a_lien_fb and e["lien"] and not art["lien_fb"]:
            cur.execute("UPDATE artistes SET lien_fb = ? WHERE id = ?", (e["lien"], art_id))
        if a_ecriture and e["ecriture"] != "0" and (not art["ecriture"] or art["ecriture"] == "0"):
            cur.execute("UPDATE artistes SET ecriture = ? WHERE id = ?", (e["ecriture"], art_id))

    if change_page:
        deplaces.append(f"{art['nom']} ({art_id}) : {art['page_code']} -> {cible_page} (serieux=1, ancien=0)")
    modifies.append(f"{art['nom']} ({art_id}) [{cible_page}]")

if not simulation:
    conn.commit()

nb_nouveaux = cur.execute(
    "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0"
    if page_code is not None else
    "SELECT COUNT(*) FROM artistes WHERE serieux = 1 AND ancien = 0",
    (page_code,) if page_code is not None else (),
).fetchone()[0]
conn.close()

# ============================ RAPPORT ============================
titre_page = page_code if page_code is not None else "toutes pages (sans déplacement)"
print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {titre_page} | serieux = {serieux} | ancien = {ancien}\n")

print(f"🆕 {len(modifies)} artiste(s) {'qui seraient passés' if simulation else 'passés'} en nouveau :")
for m in modifies:
    print(f"  ✅ {m}")

if deplaces:
    print(f"\n🚚 Dont {len(deplaces)} déplacé(s) :")
    for d in deplaces:
        print(f"  ➡️ {d}")

if deja_nouveaux:
    print(f"\nℹ️ {len(deja_nouveaux)} déjà en nouveau (serieux=1, ancien=0) :")
    for d in deja_nouveaux:
        print(f"  - {d}")

if introuvables:
    print(f"\n🔎 {len(introuvables)} INTROUVABLE(S) dans la base (utilise ajouter-artistes.py s'ils sont inexistants) :")
    for n in introuvables:
        print(f"  - {n}")

if incoherences:
    print(f"\n⚠️ {len(incoherences)} incohérence(s) à vérifier :")
    for i in incoherences:
        print(f"  - {i}")

note = " (avant application, simulation)" if simulation else ""
print(f"\n👥 Nouveaux sur '{titre_page}' : {nb_nouveaux}{note}")