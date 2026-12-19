import argparse
import re
import sqlite3
import unicodedata
from datetime import datetime

DB_PATH = "bm.db"
FICHIER_LISTE = "nettoyer-rapport-anciens.txt"

# ======================= CONFIG =======================
page_code = "bmcg"     # page où sont créés les artistes absents de la base (qui ont un lien)
serieux = 1
ancien = 1
# ======================================================

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--liste")
parser.add_argument("--page")
parser.add_argument("--serieux", type=int)
parser.add_argument("--ancien", type=int)
args, _ = parser.parse_known_args()

if args.liste:
    FICHIER_LISTE = args.liste
if args.page:
    page_code = args.page
if args.serieux is not None:
    serieux = args.serieux
if args.ancien is not None:
    ancien = args.ancien


MOTIF_ID_SURNOM = re.compile(
    r"^(?:-\s*|\[\d+\s*contenu\(s\)\]\s*)?(.+?)\s*\(\s*(?:(?:ancien|nouveau)\s*\|\s*)?id\s*:\s*(.+?)\s*\|\s*surnom\s*:\s*(.*?)\s*\)\s*$",
    re.IGNORECASE,
)
MOTIF_LIGNE_RESUME = re.compile(r"^-\s*Artistes avec\b.*:\s*\d+\s*$", re.IGNORECASE)
MOTIF_ENTETE_RAPPORT = re.compile(r"^.+,\s*\d+\s*artistes?\s*$", re.IGNORECASE)
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png", ".webp")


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


def nettoyer_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def nettoyer_id(texte):
    return re.sub(r"\s+", "-", nettoyer_texte(texte))


def cle_lien(url):
    """Identifie un profil Facebook, peu importe la fin du lien (/reels, &sk=reels_tab...)."""
    if not url:
        return None
    m = MOTIF_PROFIL_ID.search(url)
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


def lire_entrees(texte_brut):
    entrees = []
    lignes_non_vides = [l.strip() for l in texte_brut.splitlines() if l.strip()]

    if "**" in lignes_non_vides:
        sections = re.split(r"(?m)^\s*\*\*\s*$", texte_brut)
        for sec in sections:
            lignes = [l.strip() for l in sec.splitlines() if l.strip() and not ligne_ignoree(l.strip())]
            if not lignes:
                continue

            if MOTIF_ID_SURNOM.match(lignes[0]):
                entrees.extend(lire_entrees_simples(lignes))
                continue

            entete = []
            lien = ""
            for l in lignes:
                if est_media_lien_ou_phrase(l):
                    if l.lower().startswith("http") and not lien:
                        lien = l
                elif not lien and len(entete) < 2:
                    entete.append(re.sub(r"\s*--+\s*$", "", l).strip())

            if len(entete) >= 2:
                entrees.append({
                    "nom": entete[1],
                    "id": "",
                    "surnom": "",
                    "ecriture": entete[0],
                    "lien": lien,
                })
            elif len(entete) == 1:
                entrees.append({
                    "nom": entete[0],
                    "id": "",
                    "surnom": "",
                    "ecriture": "0",
                    "lien": lien,
                })
        return entrees

    return lire_entrees_simples([l for l in lignes_non_vides if not ligne_ignoree(l)])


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
                if not nom_propre:
                    continue
                dernier = {"nom": nom_propre, "id": "", "surnom": "", "ecriture": "0", "lien": ""}
                entrees.append(dernier)

    return entrees


def chercher(cur, e, a_surnom, liens_bd, index_noms_bd, index_ecritures_bd):
    """Cherche sur toutes les pages : id, nom, surnom, ecriture/ecriture2/ecriture3, puis lien."""
    if e["id"]:
        res = cur.execute(
            "SELECT id, nom, page_code FROM artistes WHERE LOWER(id) = ?",
            (e["id"].lower(),),
        ).fetchall()
        if res:
            return res

    if e["surnom"] and a_surnom:
        cle_s = nettoyer_texte(e["surnom"])
        if cle_s in index_noms_bd:
            return index_noms_bd[cle_s]

    if e["nom"]:
        propre = nettoyer_texte(e["nom"])
        slug = propre.replace(" ", "-")
        for cle in (propre, slug):
            if cle in index_noms_bd:
                return index_noms_bd[cle]
        if propre in index_ecritures_bd:
            return index_ecritures_bd[propre]

    if e["lien"]:
        res = cur.execute(
            "SELECT id, nom, page_code FROM artistes WHERE lien_fb = ?",
            (e["lien"],),
        ).fetchall()
        if res:
            return res

        k = cle_lien(e["lien"])
        if k and k in liens_bd:
            ids = liens_bd[k]
            marques = ",".join("?" for _ in ids)
            return cur.execute(
                f"SELECT id, nom, page_code FROM artistes WHERE id IN ({marques})", ids
            ).fetchall()

    return []


def creer_artiste(cur, e, a_surnom, a_ecriture, aujourdhui):
    """Crée l'artiste sur page_code. Retourne (id, nom)."""
    nom = e["nom"]
    base_id = e["id"] or nettoyer_id(nom)
    art_id = base_id
    i = 2
    while cur.execute("SELECT 1 FROM artistes WHERE LOWER(id) = ?", (art_id.lower(),)).fetchone():
        art_id = f"{base_id}-{i}"
        i += 1

    # Un tout nouvel artiste commence à likes=1 (ancien=0) : il faut likes=2+ pour ancien=1
    ancien_init = 0 if (serieux == 1 and ancien == 1) else ancien
    likes_init = 1 if serieux == 1 else 0
    date_init = aujourdhui if serieux == 1 else ""

    colonnes = ["id", "page_code", "nom", "lien_fb", "serieux", "ancien", "likes", "dernier_like_date"]
    valeurs = [art_id, page_code, nom, e["lien"], serieux, ancien_init, likes_init, date_init]
    if a_surnom:
        colonnes.append("surnom")
        valeurs.append(e["surnom"] or nom)
    if a_ecriture:
        colonnes.append("ecriture")
        valeurs.append(e.get("ecriture") or "0")

    marques = ", ".join("?" for _ in colonnes)
    cur.execute(f"INSERT INTO artistes ({', '.join(colonnes)}) VALUES ({marques})", valeurs)
    return art_id, nom


with open(FICHIER_LISTE, "r", encoding="utf-8-sig") as f:
    texte_brut = f.read()

entrees = lire_entrees(texte_brut)
aujourdhui = datetime.now().strftime("%d-%m-%Y")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

assurer_colonnes_likes(cur, conn)

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

liens_bd = {}
index_noms_bd = {}
index_ecritures_bd = {}

for r in cur.execute("SELECT * FROM artistes").fetchall():
    item = (r["id"], r["nom"], r["page_code"])

    if r["lien_fb"]:
        k = cle_lien(r["lien_fb"])
        if k:
            liens_bd.setdefault(k, []).append(r["id"])

    for col in ("id", "nom", "surnom"):
        if col in cols and r[col]:
            cle = nettoyer_texte(r[col])
            liste = index_noms_bd.setdefault(cle, [])
            if item not in liste:
                liste.append(item)

    for col_e in ("ecriture", "ecriture2", "ecriture3"):
        if col_e in cols and r[col_e] and r[col_e].strip() not in ("", "0"):
            cle_e = nettoyer_texte(r[col_e])
            liste = index_ecritures_bd.setdefault(cle_e, [])
            if item not in liste:
                liste.append(item)

print(f"serieux = {serieux} | ancien = {ancien} | création sur : {page_code}\n")

modifies = 0
ignores_likes = 0
crees = 0
deja_faits = set()

for e in entrees:
    resultats = chercher(cur, e, a_surnom, liens_bd, index_noms_bd, index_ecritures_bd)

    if resultats:
        for art_id, art_nom, art_page in resultats:
            if art_id in deja_faits:
                continue
            deja_faits.add(art_id)

            if serieux == 1 and ancien == 1:
                row_l = cur.execute(
                    "SELECT COALESCE(likes, 0), COALESCE(dernier_like_date, '') FROM artistes WHERE id = ?",
                    (art_id,),
                ).fetchone()
                likes_act = int(row_l[0] or 0)
                dernier_like = (row_l[1] or "").strip()

                if dernier_like == aujourdhui:
                    if likes_act >= 3:
                        cur.execute(
                            "UPDATE artistes SET serieux = 1, ancien = 1 WHERE id = ?",
                            (art_id,),
                        )
                        modifies += 1
                        print(f"✅ {art_nom} ({art_id}) [{art_page}] (likes={likes_act}, déjà compté aujourd'hui)")
                    else:
                        ignores_likes += 1
                        print(f"⏭️ {art_nom} ({art_id}) [{art_page}] ignoré (likes={likes_act}, réservé à mettre-nouveau)")
                elif likes_act >= 2:
                    nouveau_likes = likes_act + 1
                    cur.execute(
                        "UPDATE artistes SET serieux = 1, ancien = 1, likes = ?, dernier_like_date = ? WHERE id = ?",
                        (nouveau_likes, aujourdhui, art_id),
                    )
                    modifies += 1
                    print(f"✅ {art_nom} ({art_id}) [{art_page}] (likes: {likes_act} -> {nouveau_likes})")
                else:
                    ignores_likes += 1
                    print(f"⏭️ {art_nom} ({art_id}) [{art_page}] ignoré : likes={likes_act} (< 2, doit passer par mettre-nouveau)")
            else:
                cur.execute(
                    "UPDATE artistes SET serieux = ?, ancien = ? WHERE id = ?",
                    (serieux, ancien, art_id),
                )
                modifies += 1
                print(f"✅ {art_nom} ({art_id}) [{art_page}]")
        continue

    if e["nom"] and e["lien"]:
        art_id, art_nom = creer_artiste(cur, e, a_surnom, a_ecriture, aujourdhui)
        deja_faits.add(art_id)
        crees += 1
        print(f"🆕 {art_nom} ({art_id}) créé sur '{page_code}' en nouveau (likes=1)")
    else:
        etiquette = e["nom"] or e["lien"]
        print(f"⚠️ Introuvable : '{etiquette}' (pas de lien, donc pas créé)")

conn.commit()
conn.close()
print(
    f"\n🎉 {modifies} artiste(s) passés serieux={serieux}, ancien={ancien} | "
    f"{ignores_likes} ignoré(s) (likes < 2) | {crees} créé(s)."
)