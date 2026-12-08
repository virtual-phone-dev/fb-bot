import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_LISTE = "mettre-nouveau.txt"

# ======================= CONFIG =======================
page_code = 0           # page cible (ex: "bmfr", ou 0 pour laisser chaque artiste sur sa page actuelle)
serieux = 1
ancien = 0
simulation = 1          # 1 = simulation (affiche sans modifier) | 0 = modifie vraiment la BD
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")

page_cible = None if page_code in (0, None, "", "0") else str(page_code).strip()

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png", ".webp")
MOTIF_ID_SURNOM = re.compile(
    r"^(?:-\s*|\[\d+\s*contenu\(s\)\]\s*)?(.+?)\s*\(\s*(?:(?:ancien|nouveau)\s*\|\s*)?id\s*:\s*(.+?)\s*\|\s*surnom\s*:\s*(.*?)\s*\)\s*$",
    re.IGNORECASE,
)
MOTIF_LIGNE_RESUME = re.compile(r"^-\s*Artistes avec\b.*:\s*\d+\s*$", re.IGNORECASE)
MOTIF_ENTETE_RAPPORT = re.compile(r"^.+,\s*\d+\s*artistes?\s*$", re.IGNORECASE)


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
    if ligne.startswith("-") and not MOTIF_ID_SURNOM.match(ligne):
        return True
    return False


def ligne_ignoree(ligne):
    return (
        ligne.startswith(("📊", "🔍", "📋"))
        or bool(MOTIF_LIGNE_RESUME.match(ligne))
        or bool(MOTIF_ENTETE_RAPPORT.match(ligne))
    )


def lire_entrees_simples(lignes):
    entrees = []
    dernier = None

    for ligne in lignes:
        if ligne_ignoree(ligne):
            continue

        m = MOTIF_ID_SURNOM.match(ligne)
        if m:
            dernier = {
                "nom": m.group(1).strip(),
                "id": m.group(2).strip(),
                "surnom": m.group(3).strip(),
                "ecriture": "0",
                "lien": "",
            }
            entrees.append(dernier)
        elif ligne.lower().startswith("http"):
            if dernier is None:
                entrees.append({"nom": "", "id": "", "surnom": "", "ecriture": "0", "lien": ligne})
            elif not dernier["lien"]:
                dernier["lien"] = ligne
        elif est_media_lien_ou_phrase(ligne):
            continue
        else:
            for morceau in ligne.split(","):
                nom_propre = re.sub(r"\s*--+\s*$", "", morceau).strip()
                if nom_propre:
                    dernier = {"nom": nom_propre, "id": "", "surnom": "", "ecriture": "0", "lien": ""}
                    entrees.append(dernier)

    return entrees


def lire_entrees(texte_brut):
    entrees = []
    incoherences = []

    lignes_utiles = [
        l.strip() for l in texte_brut.splitlines()
        if l.strip() and not ligne_ignoree(l.strip())
    ]

    # Mode blocs '**' (format liste.txt)
    if "**" in lignes_utiles:
        premiere_ligne = lignes_utiles[0] if lignes_utiles else ""
        debut_sans_etoiles = (premiere_ligne != "**")
        if debut_sans_etoiles and not MOTIF_ID_SURNOM.match(premiere_ligne):
            incoherences.append("Le fichier ne commence pas par '**' (le 1er bloc risque d'être ignoré).")

        sections = re.split(r"(?m)^\s*\*\*\s*$", texte_brut)
        for idx, sec in enumerate(sections):
            lignes = [l.strip() for l in sec.splitlines() if l.strip() and not ligne_ignoree(l.strip())]
            if not lignes:
                continue

            if idx == 0 and debut_sans_etoiles:
                if MOTIF_ID_SURNOM.match(lignes[0]):
                    entrees.extend(lire_entrees_simples(lignes))
                else:
                    nom_suspect = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
                    incoherences.append(f"'{nom_suspect}' : '**' manquant au début, bloc ignoré.")
                continue

            if MOTIF_ID_SURNOM.match(lignes[0]):
                entrees.extend(lire_entrees_simples(lignes))
                continue

            if est_media_lien_ou_phrase(lignes[0]):
                incoherences.append(f"Section #{idx} : nom d'artiste manquant après '**' (trouvé '{lignes[0]}').")
                continue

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
                elif l.lower().endswith(EXTENSIONS_OK) or (l.startswith("-") and not MOTIF_ID_SURNOM.match(l)):
                    continue
                else:
                    incoherences.append(
                        f"Ligne non reconnue '{l}' dans le bloc de '{nom}' (oubli probable de '**'). Bloc ignoré."
                    )
                    oubli_etoiles = True
                    break

            if not oubli_etoiles:
                entrees.append({"nom": nom, "id": "", "surnom": "", "ecriture": ecriture, "lien": lien_fb})

        return entrees, incoherences

    # Mode bilan / simple / rapport (sans '**')
    return lire_entrees_simples(lignes_utiles), incoherences


def tables_liees(cur):
    """Autres tables avec page_code ET artiste_id : elles suivent l'artiste."""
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

if page_cible is not None and not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_cible,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_cible}' n'existe pas dans la table pages.")

liens_bd = {}
index_noms_bd = {}
index_ecritures_bd = {}

for r in cur.execute("SELECT * FROM artistes").fetchall():
    if a_lien_fb and r["lien_fb"]:
        k = cle_lien(r["lien_fb"])
        if k:
            liens_bd.setdefault(k, []).append(r)

    for col in ("id", "nom", "surnom"):
        if col in cols and r[col]:
            cle = nettoyer_texte(r[col])
            liste = index_noms_bd.setdefault(cle, [])
            if all(x["id"] != r["id"] for x in liste):
                liste.append(r)

    for col_e in ("ecriture", "ecriture2", "ecriture3"):
        if col_e in cols and r[col_e] and r[col_e].strip() not in ("", "0"):
            cle_e = nettoyer_texte(r[col_e])
            liste = index_ecritures_bd.setdefault(cle_e, [])
            if all(x["id"] != r["id"] for x in liste):
                liste.append(r)


def trouver(e):
    if e["id"] and e["id"].lower() in index_noms_bd:
        return index_noms_bd[e["id"].lower()], "id"

    if e["surnom"] and a_surnom:
        cle_s = nettoyer_texte(e["surnom"])
        if cle_s in index_noms_bd:
            return index_noms_bd[cle_s], "surnom"

    if e["nom"]:
        propre = nettoyer_texte(e["nom"])
        slug_simple = propre.replace(" ", "-")
        slug_sans_acc = sans_accents_slug(e["nom"])
        for c in (propre, slug_simple, slug_sans_acc):
            if c in index_noms_bd:
                return index_noms_bd[c], "nom"
        if propre in index_ecritures_bd:
            return index_ecritures_bd[propre], "ecriture"

    k = cle_lien(e["lien"])
    if k and k in liens_bd:
        return liens_bd[k], "lien"

    return [], None


autres_tables = tables_liees(cur)

modifies = []
deplaces = []
deja_nouveaux = []
introuvables = []
deja_faits = set()

for e in entrees:
    nom = e["nom"] or e["lien"]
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

    cible_page = page_cible if page_cible is not None else art["page_code"]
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

nb_nouveaux = None
if page_cible is not None:
    nb_nouveaux = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0",
        (page_cible,),
    ).fetchone()[0]

conn.close()

# ============================ RAPPORT ============================
if page_cible is not None:
    print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {page_cible} | serieux = {serieux} | ancien = {ancien}\n")
else:
    print(f"{'🧪 SIMULATION - ' if simulation else ''}serieux = {serieux} | ancien = {ancien}\n")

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

if page_cible is not None:
    note = " (avant application, simulation)" if simulation else ""
    print(f"\n👥 Nouveaux sur '{page_cible}' : {nb_nouveaux}{note}")