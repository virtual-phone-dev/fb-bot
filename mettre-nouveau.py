import argparse
import os
import re
import sqlite3
import unicodedata
from datetime import datetime

DB_PATH = "bm.db"
FICHIER_LISTE = "mettre-nouveau.txt"
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

# ======================= CONFIG =======================
mode_autres_liste = 1       # 0 = mode normal (mettre-nouveau.txt) | 1 = lit liste-pages-mode-parallele.txt (r {page}.txt pour chaque page = 1)
page_code = 0               # (mode_autres_liste = 0) page cible (ex: "bmfr", ou 0 pour laisser chaque artiste sur sa page actuelle)
simulation = 0              # 1 = simulation (affiche sans modifier) | 0 = modifie vraiment la BD
# ======================================================

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png", ".webp")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}
MOTIF_SEPARATEUR = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*$")
MOTIF_SECTION_REVENU = re.compile(r"^revenu\s*\(\s*([a-z0-9_-]+)\s*\)\s*$", re.IGNORECASE)
MOTIF_ID_SURNOM = re.compile(
    r"^(?:-\s*|\[\d+\s*contenu\(s\)\]\s*)?(.+?)\s*\(\s*(?:(?:ancien|nouveau)\s*\|\s*)?id\s*:\s*(.+?)\s*\|\s*surnom\s*:\s*(.*?)\s*\)\s*$",
    re.IGNORECASE,
)
MOTIF_LIGNE_RESUME = re.compile(r"^-\s*Artistes avec\b.*:\s*\d+\s*$", re.IGNORECASE)
MOTIF_ENTETE_RAPPORT = re.compile(r"^.+,\s*\d+\s*artistes?\s*$", re.IGNORECASE)


def assurer_colonnes_likes(cur, conn):
    cols_art = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    modif = False
    if "likes" not in cols_art:
        cur.execute("ALTER TABLE artistes ADD COLUMN likes INTEGER DEFAULT 0")
        cur.execute("UPDATE artistes SET likes = 2 WHERE serieux = 1 AND ancien = 1")
        modif = True
    if "dernier_like_date" not in cols_art:
        cur.execute("ALTER TABLE artistes ADD COLUMN dernier_like_date TEXT DEFAULT ''")
        modif = True
    if modif:
        conn.commit()


def lire_pages_actives(chemin):
    if not os.path.isfile(chemin):
        return None
    pages = []
    vues = set()
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            l = raw.strip()
            if not l or l.startswith("#"):
                continue
            m = re.match(r"^([a-z0-9_-]+)\s*=\s*([01])\s*$", l, re.IGNORECASE)
            if m:
                pg = m.group(1).strip()
                actif = int(m.group(2))
                if actif == 1 and pg.lower() not in vues:
                    vues.add(pg.lower())
                    pages.append(pg)
            else:
                pg = l.split()[0].strip()
                if pg and pg.lower() not in vues:
                    vues.add(pg.lower())
                    pages.append(pg)
    return pages


def nettoyer_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def sans_accents_slug(texte):
    sans_acc = "".join(
        c for c in unicodedata.normalize("NFKD", texte)
        if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", "-", sans_acc.lower()).strip("-")


def est_lien_contenu(url):
    u = url.lower()
    return any(x in u for x in ("/reel/", "/videos/", "/watch", "/photo", "/share/", "/posts/", "permalink.php", "story.php"))


def cle_lien(url):
    """Identifie un profil Facebook, peu importe la fin du lien (/reels, &sk=photos...)."""
    if not url:
        return None
    if est_lien_contenu(url):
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
        ligne.lower() in MODELES_A_IGNORER
        or ligne.startswith(("#", "📊", "🔍", "📋"))
        or bool(MOTIF_LIGNE_RESUME.match(ligne))
        or bool(MOTIF_ENTETE_RAPPORT.match(ligne))
    )


def lire_entrees_simples(lignes):
    entrees = []
    dernier = None
    section_courante = None

    for ligne in lignes:
        if ligne_ignoree(ligne):
            continue

        m_sec = MOTIF_SECTION_REVENU.match(ligne)
        if m_sec:
            section_courante = m_sec.group(1).strip().lower()
            dernier = None
            continue

        m = MOTIF_ID_SURNOM.match(ligne)
        if m:
            dernier = {
                "nom": m.group(1).strip(),
                "id": m.group(2).strip(),
                "surnom": m.group(3).strip(),
                "ecriture": "0",
                "lien": "",
                "section_page": section_courante,
            }
            entrees.append(dernier)
        elif ligne.lower().startswith("http"):
            if est_lien_contenu(ligne):
                continue
            if dernier is None:
                entrees.append({
                    "nom": "", "id": "", "surnom": "", "ecriture": "0",
                    "lien": ligne, "section_page": section_courante,
                })
            elif not dernier["lien"]:
                dernier["lien"] = ligne
        elif est_media_lien_ou_phrase(ligne):
            continue
        else:
            for morceau in ligne.split(","):
                nom_propre = re.sub(r"\s*--+\s*$", "", morceau).strip()
                if nom_propre:
                    dernier = {
                        "nom": nom_propre, "id": "", "surnom": "", "ecriture": "0",
                        "lien": "", "section_page": section_courante,
                    }
                    entrees.append(dernier)

    return entrees


def lire_entrees(texte_brut):
    entrees = []
    incoherences = []

    lignes_utiles = [
        l.strip() for l in texte_brut.splitlines()
        if l.strip() and not ligne_ignoree(l.strip())
    ]

    if any(MOTIF_SEPARATEUR.match(l) for l in lignes_utiles):
        premiere_ligne = lignes_utiles[0] if lignes_utiles else ""
        debut_sans_etoiles = not bool(MOTIF_SEPARATEUR.match(premiere_ligne))
        if debut_sans_etoiles and not MOTIF_ID_SURNOM.match(premiere_ligne) and not MOTIF_SECTION_REVENU.match(premiere_ligne):
            incoherences.append("Le fichier ne commence pas par '**' (le 1er bloc risque d'être ignoré).")

        sections = MOTIF_SEPARATEUR.split(texte_brut)
        for idx, sec in enumerate(sections):
            lignes = [l.strip() for l in sec.splitlines() if l.strip() and not ligne_ignoree(l.strip())]
            if not lignes:
                continue

            if idx == 0 and debut_sans_etoiles:
                if MOTIF_ID_SURNOM.match(lignes[0]) or MOTIF_SECTION_REVENU.match(lignes[0]):
                    entrees.extend(lire_entrees_simples(lignes))
                else:
                    nom_suspect = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
                    incoherences.append(f"'{nom_suspect}' : '**' manquant au début, bloc ignoré.")
                continue

            if MOTIF_ID_SURNOM.match(lignes[0]):
                entrees.extend(lire_entrees_simples(lignes))
                continue

            l0_low = lignes[0].lower()
            if (
                (l0_low.startswith("http") and est_lien_contenu(lignes[0]))
                or l0_low.endswith(EXTENSIONS_OK)
                or (lignes[0].startswith("-") and not MOTIF_ID_SURNOM.match(lignes[0]))
            ):
                incoherences.append(f"Section #{idx} : nom d'artiste manquant après '**' (trouvé '{lignes[0]}').")
                continue

            entete = []
            lien_fb = ""
            pos = 0
            while pos < len(lignes):
                l = lignes[pos]
                l_low = l.lower()
                if l_low.startswith("http"):
                    if est_lien_contenu(l):
                        break
                    if not lien_fb:
                        lien_fb = l
                    pos += 1
                    continue
                if l_low.endswith(EXTENSIONS_OK) or (l.startswith("-") and not MOTIF_ID_SURNOM.match(l)):
                    break
                entete.append(re.sub(r"\s*--+\s*$", "", l).strip())
                pos += 1

            premier_media = lignes[pos] if pos < len(lignes) else ""
            if premier_media.lower().startswith("http") and est_lien_contenu(premier_media):
                if len(entete) < 2:
                    incoherences.append(
                        f"'{entete[0] if entete else (lien_fb or '?')}' : code phrase ou nom manquant avant le lien vidéo '{premier_media}'."
                    )
                    continue
                entete = entete[:-1]

            if not entete:
                incoherences.append(
                    f"Section #{idx} : nom d'artiste manquant après '**' (trouvé '{lien_fb or lignes[0]}')."
                )
                continue

            if len(entete) >= 3:
                incoherences.append(
                    f"'{entete[0]}' : trop de lignes ({entete}) avant '{premier_media}' (oubli probable de '**'). Bloc ignoré."
                )
                continue

            if len(entete) == 2:
                ecriture = entete[0]
                nom = entete[1]
            else:
                ecriture = "0"
                nom = entete[0]

            oubli_etoiles = False
            dans_phrase = False
            reste_lignes = lignes[pos:]

            for i_rel, l in enumerate(reste_lignes):
                l_low = l.lower()
                if l_low.startswith("http"):
                    dans_phrase = False
                    if not est_lien_contenu(l) and not lien_fb:
                        lien_fb = l
                elif l_low.endswith(EXTENSIONS_OK):
                    dans_phrase = False
                    continue
                elif l.startswith("-") and not MOTIF_ID_SURNOM.match(l):
                    dans_phrase = True
                    continue
                else:
                    suite = reste_lignes[i_rel + 1] if (i_rel + 1) < len(reste_lignes) else ""
                    if suite.lower().startswith("http") and est_lien_contenu(suite):
                        dans_phrase = False
                        continue
                    if dans_phrase and (l.startswith("🎶") or "@" in l):
                        continue
                    incoherences.append(
                        f"Ligne non reconnue '{l}' dans le bloc de '{nom}' (oubli probable de '**'). Bloc ignoré."
                    )
                    oubli_etoiles = True
                    break

            if not oubli_etoiles:
                entrees.append({
                    "nom": nom, "id": "", "surnom": "", "ecriture": ecriture,
                    "lien": lien_fb, "section_page": None,
                })

        return entrees, incoherences

    return lire_entrees_simples(lignes_utiles), incoherences


def traiter_fichier(conn, cur, cols, a_surnom, a_ecriture, a_lien_fb, pages_existantes, aujourdhui, fichier_liste, page_cible, etiquette_multi=""):
    with open(fichier_liste, "r", encoding="utf-8-sig") as f:
        texte_brut = f.read()

    entrees, incoherences = lire_entrees(texte_brut)

    if filtre_section:
        entrees = [e for e in entrees if (e.get("section_page") or "") == filtre_section]
        if not entrees:
            print(f"ℹ️ Aucun revenu dans '{fichier_liste}' pour '{filtre_section}'.")
            return {"status": "empty", "page": page_cible or "?", "fichier": fichier_liste, "modifies": 0, "non_modifies": 0, "deja": 0, "reinit": 0, "introuvables": 0, "incoherences": 0}

    for e in entrees:
        sp = e.get("section_page")
        if sp and sp not in pages_existantes:
            print(f"❌ La page '{sp}' (trouvée dans revenu ({sp})) n'existe pas dans la table pages.")
            return {"status": "error", "page": sp, "fichier": fichier_liste, "modifies": 0, "non_modifies": 0, "deja": 0, "reinit": 0, "introuvables": 0, "incoherences": 1}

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

    modifies = []
    non_modifies = []
    deja_nouveaux = []
    introuvables = []
    deja_faits = set()

    for e in entrees:
        nom = e["nom"] or e["lien"]
        rows, par = trouver(e)

        if not rows:
            introuvables.append(nom)
            continue

        cible_attendue = e.get("section_page") or page_cible

        if len(rows) > 1 and cible_attendue:
            sur_page = [r for r in rows if r["page_code"] == cible_attendue]
            if len(sur_page) == 1:
                rows = sur_page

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

        # Si l'artiste appartient à une autre page que la page cible : on ne le touche pas, on le signale juste
        if cible_attendue is not None and art["page_code"] != cible_attendue:
            likes_act_nm = int(art["likes"] or 0)
            non_modifies.append(
                f"{art['nom']} ({art['page_code']}) - serieux={art['serieux']}, ancien={art['ancien']} , likes={likes_act_nm}"
            )
            continue

        cle = cle_lien(e["lien"])
        if a_lien_fb and cle and art["lien_fb"]:
            cle_bd = cle_lien(art["lien_fb"])
            if cle_bd and cle_bd != cle:
                incoherences.append(
                    f"'{nom}' : le lien du fichier ne correspond pas à celui en BD ({art['lien_fb']}). Rien modifié."
                )
                continue

        likes_act = int(art["likes"] or 0)
        dernier_like = (art["dernier_like_date"] or "").strip()

        if incrementer_likes == 1:
            if art["ancien"] == 1 and art["serieux"] == 1:
                deja_nouveaux.append(f"{art['nom']} ({art_id}) [{art['page_code']}] (déjà ancien=1, ignoré)")
                continue
            nouveau_likes = likes_act if dernier_like == aujourdhui else (likes_act + 1)
            nouvelle_date_like = aujourdhui
        elif incrementer_likes == 2:
            nouveau_likes = likes_act
            nouvelle_date_like = dernier_like
        else:
            nouveau_likes = 0
            nouvelle_date_like = aujourdhui if marquer_like_aujourdhui == 1 else ""

        change_statut = (art["serieux"] != serieux or art["ancien"] != ancien)
        change_likes = (nouveau_likes != likes_act or nouvelle_date_like != dernier_like)

        if not change_statut and not change_likes:
            deja_nouveaux.append(f"{art['nom']} ({art_id}) [{art['page_code']}] (likes={likes_act})")
            continue

        if not simulation:
            cur.execute(
                "UPDATE artistes SET serieux = ?, ancien = ?, likes = ?, dernier_like_date = ? WHERE id = ?",
                (serieux, ancien, nouveau_likes, nouvelle_date_like, art_id),
            )
            if a_lien_fb and e["lien"] and not art["lien_fb"]:
                cur.execute("UPDATE artistes SET lien_fb = ? WHERE id = ?", (e["lien"], art_id))
            if a_ecriture and e["ecriture"] != "0" and (not art["ecriture"] or art["ecriture"] == "0"):
                cur.execute("UPDATE artistes SET ecriture = ? WHERE id = ?", (e["ecriture"], art_id))

        if incrementer_likes == 1:
            info_likes = f" (likes: {likes_act} -> {nouveau_likes})" if nouveau_likes != likes_act else f" (likes={nouveau_likes})"
        elif incrementer_likes == 2:
            info_likes = f" (likes={likes_act} inchangé)"
        else:
            info_likes = f" (likes: {likes_act} -> 0)" if likes_act != 0 else " (likes=0)"

        note_ancien = " (était ancien=1 -> remis nouveau)" if art["ancien"] == 1 else ""
        modifies.append(f"{art['nom']} ({art_id}) [{art['page_code']}]{info_likes}{note_ancien}")

    nb_reinit = 0
    if reinit_absents == 1 and page_cible is not None:
        if simulation:
            nb_reinit = cur.execute(
                """
                SELECT COUNT(*) FROM artistes
                WHERE page_code = ? AND serieux = 0
                  AND (COALESCE(likes, 0) != 0 OR COALESCE(dernier_like_date, '') != '')
                """,
                (page_cible,),
            ).fetchone()[0]
        else:
            cur.execute(
                """
                UPDATE artistes
                SET likes = 0, dernier_like_date = ''
                WHERE page_code = ? AND serieux = 0
                  AND (COALESCE(likes, 0) != 0 OR COALESCE(dernier_like_date, '') != '')
                """,
                (page_cible,),
            )
            nb_reinit = cur.rowcount

    if not simulation:
        conn.commit()

    # ============================ RAPPORT PAGE ============================
    if incrementer_likes == 1:
        mode_txt = "incrément likes"
    elif incrementer_likes == 2:
        mode_txt = "likes inchangés"
    else:
        mode_txt = "likes=0"

    if etiquette_multi:
        print("=" * 60)
        print(f"📄 {etiquette_multi} {'🧪 SIMULATION - ' if simulation else ''}Page : {page_cible} | Fichier : {fichier_liste} | serieux={serieux}, ancien={ancien}, {mode_txt}\n")
    elif page_cible is not None:
        print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {page_cible} | serieux = {serieux} | ancien = {ancien} | {mode_txt}\n")
    else:
        print(f"{'🧪 SIMULATION - ' if simulation else ''}serieux = {serieux} | ancien = {ancien} | {mode_txt}\n")

    print(f"🆕 {len(modifies)} artiste(s) {'qui seraient passés' if simulation else 'passés'} en nouveau :")
    for m in modifies:
        print(f"  ✅ {m}")

    if non_modifies:
        print(f"\nNon modifier ({len(non_modifies)}) :")
        for nm in non_modifies:
            print(f"  - {nm}")

    if deja_nouveaux:
        print(f"\nℹ️ {len(deja_nouveaux)} déjà à jour en nouveau (serieux=1, ancien=0) :")
        for d in deja_nouveaux:
            print(f"  - {d}")

    if reinit_absents == 1 and page_cible is not None:
        print(f"\n🔄 {nb_reinit} artiste(s) absent(s) du rapport sur '{page_cible}' {'seraient réinitialisés' if simulation else 'réinitialisés'} à likes = 0.")

    if introuvables:
        print(f"\n🔎 {len(introuvables)} INTROUVABLE(S) dans la base (utilise ajouter-artistes.py s'ils sont inexistants) :")
        for n in introuvables:
            print(f"  - {n}")

    if incoherences:
        print(f"\n⚠️ {len(incoherences)} incohérence(s) à vérifier :")
        for i in incoherences:
            print(f"  - {i}")

    return {
        "status": "ok",
        "page": page_cible or "?",
        "fichier": fichier_liste,
        "modifies": len(modifies),
        "non_modifies": len(non_modifies),
        "deja": len(deja_nouveaux),
        "reinit": nb_reinit,
        "introuvables": len(introuvables),
        "incoherences": len(incoherences),
    }


# ===================== PARAMÈTRES INTERNES & ARGUMENTS (PILOTÉS PAR chef.py) =====================
serieux = 1
ancien = 0
incrementer_likes = 2       # 2 = ne touche pas aux likes (défaut manuel) | 1 = +1 | 0 = remet à 0
reinit_absents = 0
marquer_like_aujourdhui = 0

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--liste")
parser.add_argument("--page")
parser.add_argument("--filtre-section")
parser.add_argument("--simulation", type=int)
parser.add_argument("--incrementer-likes", type=int)
parser.add_argument("--reinit-absents", type=int)
parser.add_argument("--marquer-like-aujourdhui", action="store_true")
parser.add_argument("--mode-autres-liste", type=int)
args, _ = parser.parse_known_args()

if args.liste:
    FICHIER_LISTE = args.liste
if args.page is not None:
    page_code = args.page
if args.simulation is not None:
    simulation = args.simulation
if args.incrementer_likes is not None:
    incrementer_likes = args.incrementer_likes
if args.reinit_absents is not None:
    reinit_absents = args.reinit_absents
if args.marquer_like_aujourdhui:
    marquer_like_aujourdhui = 1
if args.mode_autres_liste is not None:
    mode_autres_liste = args.mode_autres_liste
elif args.liste or args.page is not None:
    mode_autres_liste = 0

filtre_section = args.filtre_section.strip().lower() if args.filtre_section else None

if mode_autres_liste not in (0, 1):
    raise SystemExit("❌ 'mode_autres_liste' doit valoir 1 ou 0.")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")
if incrementer_likes not in (0, 1, 2):
    raise SystemExit("❌ 'incrementer-likes' doit valoir 0 (likes=0), 1 (+1) ou 2 (ne touche pas aux likes).")
if reinit_absents not in (0, 1):
    raise SystemExit("❌ 'reinit-absents' doit valoir 1 ou 0.")

page_cible_config = None if page_code in (0, None, "", "0") else str(page_code).strip()

# ============================ INITIALISATION & EXÉCUTION ============================
aujourdhui = datetime.now().strftime("%d-%m-%Y")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

assurer_colonnes_likes(cur, conn)

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols
a_lien_fb = "lien_fb" in cols

pages_bd = [r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()]
pages_existantes = set(pages_bd)
map_pages_bd = {p.lower(): p for p in pages_bd}

if mode_autres_liste == 1:
    pages_fichier = lire_pages_actives(FICHIER_PAGES_PARALLELE)
    if pages_fichier is None:
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_PAGES_PARALLELE}'")
    if not pages_fichier:
        conn.close()
        raise SystemExit(f"ℹ️ Aucune page activée (= 1) dans '{FICHIER_PAGES_PARALLELE}'.")

    pages_a_traiter = []
    for p in pages_fichier:
        if p.lower() in map_pages_bd:
            pages_a_traiter.append(map_pages_bd[p.lower()])
        else:
            print(f"⚠️ Page '{p}' (dans {FICHIER_PAGES_PARALLELE}) absente de la table pages -> ignorée.")
    if not pages_a_traiter:
        conn.close()
        raise SystemExit(f"❌ Aucune page valide trouvée dans '{FICHIER_PAGES_PARALLELE}'.")

    print(f"🚀 MODE MULTI-PAGES ({FICHIER_PAGES_PARALLELE}) — {len(pages_a_traiter)} page(s) : {', '.join(pages_a_traiter)}\n")
    bilan_pages = []

    for idx_pg, pg in enumerate(pages_a_traiter, start=1):
        fichier_pg = f"r {pg}.txt"
        if not os.path.isfile(fichier_pg) or os.path.getsize(fichier_pg) == 0:
            print("=" * 60)
            print(f"⏭️ [{idx_pg}/{len(pages_a_traiter)}] Page : {pg} | '{fichier_pg}' absent ou vide (ignoré).\n")
            bilan_pages.append({"status": "skip", "page": pg, "fichier": fichier_pg})
            continue

        res = traiter_fichier(
            conn, cur, cols, a_surnom, a_ecriture, a_lien_fb,
            pages_existantes, aujourdhui,
            fichier_pg, pg, etiquette_multi=f"[{idx_pg}/{len(pages_a_traiter)}]"
        )
        bilan_pages.append(res)
        print()

    conn.close()

    tot_mod = sum(b.get("modifies", 0) for b in bilan_pages if b["status"] == "ok")
    tot_nm = sum(b.get("non_modifies", 0) for b in bilan_pages if b["status"] == "ok")
    tot_deja = sum(b.get("deja", 0) for b in bilan_pages if b["status"] == "ok")
    tot_intr = sum(b.get("introuvables", 0) for b in bilan_pages if b["status"] == "ok")
    tot_inc = sum(b.get("incoherences", 0) for b in bilan_pages if b["status"] == "ok")

    if incrementer_likes == 1:
        mode_txt = "incrément likes"
    elif incrementer_likes == 2:
        mode_txt = "likes inchangés"
    else:
        mode_txt = "likes=0"

    print("=" * 60)
    print(f"📊 BILAN FINAL {'(SIMULATION) ' if simulation else ''}— {len(pages_a_traiter)} page(s) ({mode_txt}) :\n")
    for b in bilan_pages:
        if b["status"] == "skip":
            print(f"  - {b['page']:<6} : ⏭️ {b['fichier']} absent/vide (ignoré)")
        elif b["status"] == "error":
            print(f"  - {b['page']:<6} : ❌ erreur")
        else:
            print(
                f"  - {b['page']:<6} : {b['modifies']} passé(s) nouveau | "
                f"{b['non_modifies']} non modifié(s) | {b['deja']} déjà à jour | "
                f"{b['introuvables']} introuvable(s) | {b['incoherences']} incohérence(s)"
            )
    print("-" * 60)
    print(
        f"🏁 TOTAL : {tot_mod} {'qui seraient passés' if simulation else 'passés'} en nouveau | "
        f"{tot_nm} non modifié(s) | {tot_deja} déjà à jour | "
        f"{tot_intr} introuvable(s) | {tot_inc} incohérence(s)"
    )

else:
    if page_cible_config is not None and page_cible_config not in pages_existantes:
        conn.close()
        raise SystemExit(f"❌ La page '{page_cible_config}' n'existe pas dans la table pages.")
    if not os.path.isfile(FICHIER_LISTE):
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_LISTE}'")

    traiter_fichier(
        conn, cur, cols, a_surnom, a_ecriture, a_lien_fb,
        pages_existantes, aujourdhui,
        FICHIER_LISTE, page_cible_config
    )
    conn.close()