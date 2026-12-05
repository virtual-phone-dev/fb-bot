import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_LISTE = "ajouter-nouveaux-artistes.txt"

# ======================= CONFIG =======================
page_code = "bmbj"    # page où sont créés les artistes absents de la base (seulement s'ils ont un lien)
serieux = 1
ancien = 0          # les revenants repartent comme des nouveaux
# ======================================================


def nettoyer_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def nettoyer_id(texte):
    return re.sub(r"\s+", "-", nettoyer_texte(texte))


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
        if ligne.startswith("http"):
            if dernier is None:
                orphelins.append(ligne)
            elif not dernier["lien"]:
                dernier["lien"] = ligne          # le 1er lien suffit
                dernier["lien_apres_liste"] = dernier["multi"]
            continue
        morceaux = [re.sub(r"\s*--+\s*$", "", m).strip() for m in ligne.split(",")]
        morceaux = [m for m in morceaux if m]
        for m in morceaux:
            dernier = {"nom": m, "lien": "", "multi": len(morceaux) > 1, "lien_apres_liste": False}
            entrees.append(dernier)
    return entrees, orphelins


with open(FICHIER_LISTE, "r", encoding="utf-8-sig") as f:
    lignes = [l.strip() for l in f.readlines() if l.strip()]

entrees, orphelins = lire_entrees(lignes)

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols
a_mois = "mois" in cols
a_probleme = "problematique" in cols

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

# Index des liens déjà enregistrés : clé du profil -> artistes
liens_bd = {}
for r in cur.execute("SELECT id, nom, lien_fb FROM artistes WHERE lien_fb IS NOT NULL AND lien_fb != ''").fetchall():
    k = cle_lien(r["lien_fb"])
    if k:
        liens_bd.setdefault(k, []).append(r["id"])


def trouver(e):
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

    k = cle_lien(e["lien"])
    if k and k in liens_bd:
        ids = liens_bd[k]
        rows = cur.execute(
            f"SELECT * FROM artistes WHERE id IN ({','.join('?' * len(ids))})", ids
        ).fetchall()
        return rows, "lien"
    return [], None


revenus = []
crees = []
a_ajouter = []       # introuvables sans lien : à compléter dans le .txt
incoherences = []
deja_faits = set()

for e in entrees:
    nom = e["nom"]
    cle = cle_lien(e["lien"])

    if e["lien_apres_liste"]:
        incoherences.append(f"'{nom}' : son lien suit une ligne à plusieurs noms, vérifie qu'il est bien à lui.")

    rows, par = trouver(e)

    # ---------- Artiste introuvable ----------
    if not rows:
        if e["lien"]:
            art_id = nettoyer_id(nom)
            if cur.execute("SELECT 1 FROM artistes WHERE id = ?", (art_id,)).fetchone():
                incoherences.append(f"'{nom}' : introuvable par son nom mais l'id '{art_id}' est déjà pris, création impossible.")
                continue
            colonnes = ["id", "page_code", "nom", "lien_fb", "serieux", "ancien"]
            valeurs = [art_id, page_code, nom, e["lien"], serieux, ancien]
            if a_surnom:
                colonnes.append("surnom"); valeurs.append(nom)
            if a_ecriture:
                colonnes.append("ecriture"); valeurs.append("0")
            cur.execute(
                f"INSERT INTO artistes ({', '.join(colonnes)}) VALUES ({', '.join('?' * len(colonnes))})",
                valeurs,
            )
            crees.append(f"{nom} ({art_id}) créé sur '{page_code}'")
            incoherences.append(f"'{nom}' vient d'être créé : il n'a encore AUCUNE vidéo, passe-le par generer-liste.py.")
        else:
            a_ajouter.append(nom)
        continue

    # ---------- Plusieurs artistes trouvés ----------
    if len(rows) > 1:
        liste = ", ".join(f"{r['nom']} ({r['id']})" for r in rows)
        incoherences.append(f"'{nom}' correspond à {len(rows)} artistes : {liste}. Rien modifié.")
        continue

    art = rows[0]
    art_id = art["id"]

    if art_id in deja_faits:
        incoherences.append(f"'{nom}' apparaît 2 fois dans la liste (même artiste : {art['nom']}).")
        continue
    deja_faits.add(art_id)

    # ---------- Vérifications de cohérence ----------
    if par == "lien" and propre_nom_diff(art, nom) if False else False:
        pass
    if par == "lien":
        incoherences.append(f"'{nom}' retrouvé seulement par son lien : c'est '{art['nom']}' ({art_id}) en base. Vérifie le nom.")

    if cle and art["lien_fb"]:
        cle_bd = cle_lien(art["lien_fb"])
        if cle_bd and cle_bd != cle:
            incoherences.append(f"'{nom}' : le lien du fichier ne correspond pas à celui en base ({art['lien_fb']}). Rien modifié.")
            continue
    if cle and cle in liens_bd and art_id not in liens_bd[cle]:
        incoherences.append(f"'{nom}' : son lien appartient à un autre artiste en base ({', '.join(liens_bd[cle])}). Rien modifié.")
        continue

    if a_probleme and art["problematique"] == 1:
        incoherences.append(f"'{art['nom']}' est marqué problématique : non remis en nouveau.")
        continue

    if art["serieux"] == 1 and art["ancien"] == 1:
        incoherences.append(f"'{art['nom']}' est déjà un FIDÈLE (serieux=1, ancien=1) : non modifié, ce n'est pas un revenant.")
        continue

    if art["serieux"] == 1 and art["ancien"] == 0:
        incoherences.append(f"'{art['nom']}' est déjà un nouveau (serieux=1, ancien=0) : non modifié.")
        continue

    nb_ct = cur.execute("SELECT COUNT(*) FROM contenus WHERE artiste_id = ?", (art_id,)).fetchone()[0]
    if nb_ct == 0:
        incoherences.append(f"'{art['nom']}' n'a AUCUN contenu (vidéo) en base : le robot ne pourra pas le publier.")

    # ---------- Remise en nouveau ----------
    sets = ["serieux = ?", "ancien = ?"]
    params = [serieux, ancien]

    # jamais publié pour le robot : il entre dans la rafale
    if e["lien"] and not art["lien_fb"]:
        sets.append("lien_fb = ?")
        params.append(e["lien"])
    cur.execute(f"UPDATE artistes SET {', '.join(sets)} WHERE id = ?", params + [art_id])
    revenus.append(f"{art['nom']} ({art_id}) [{art['page_code']}] : serieux {art['serieux']}->{serieux}, ancien {art['ancien']}->{ancien}")

for l in orphelins:
    incoherences.append(f"Lien sans nom au-dessus : {l}")

conn.commit()
conn.close()

# ============================ RAPPORT ============================
print(f"🔁 {len(revenus)} revenant(s) remis en nouveau (serieux={serieux}, ancien={ancien}, sans déplacement)")
for r in revenus:
    print(f"  ✅ {r}")

if crees:
    print(f"\n🆕 {len(crees)} artiste(s) créé(s) avec leur lien :")
    for c in crees:
        print(f"  🆕 {c}")

if a_ajouter:
    print(f"\n🔎 {len(a_ajouter)} artiste(s) INTROUVABLE(S) : mets leur lien dans {FICHIER_LISTE} puis relance :")
    for n in a_ajouter:
        print(f"  - {n}")

if incoherences:
    print(f"\n⚠️ {len(incoherences)} incohérence(s) à vérifier :")
    for i in incoherences:
        print(f"  - {i}")

if not (a_ajouter or incoherences):
    print("\n✅ Aucun problème détecté.")