import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_LISTE = "mettre-revenus.txt"

# ======================= CONFIG =======================
revenu = 1        # 1 = marquer comme revenu, 0 = retirer la marque
# ======================================================

# [2 contenu(s)]  fico (nouveau | id: fico | surnom: fico)
MOTIF_ENTETE = re.compile(
    r"^\[\d+\s*contenu\(s\)\]\s*(.+?)\s*\((?:nouveau|ancien)\s*\|\s*id\s*:\s*(.+?)\s*\|\s*surnom\s*:\s*(.*?)\)\s*$",
    re.IGNORECASE,
)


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
        if ligne.startswith("📊") or re.match(r"^-\s*Artistes avec .*:\s*\d+\s*$", ligne):
            continue                                   # résumé du bilan : ignoré
        m = MOTIF_ENTETE.match(ligne)
        if m:
            dernier = {"nom": m.group(1).strip(), "id": m.group(2).strip(),
                       "surnom": m.group(3).strip(), "lien": ""}
            entrees.append(dernier)
        elif ligne.startswith("http"):
            if dernier is None:
                orphelins.append(ligne)
            elif not dernier["lien"]:
                dernier["lien"] = ligne
        else:
            # nom simple (un ou plusieurs séparés par des virgules)
            for morceau in ligne.split(","):
                nom = re.sub(r"\s*--+\s*$", "", morceau).strip()
                if nom:
                    dernier = {"nom": nom, "id": "", "surnom": "", "lien": ""}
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
if "revenu" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN revenu INTEGER DEFAULT 0")
    print("✅ Colonne 'revenu' créée\n")

liens_bd = {}
for r in cur.execute("SELECT id, lien_fb FROM artistes WHERE lien_fb IS NOT NULL AND lien_fb != ''").fetchall():
    k = cle_lien(r["lien_fb"])
    if k:
        liens_bd.setdefault(k, []).append(r["id"])


def trouver(e):
    # 1) id exact (cas du bilan)
    if e["id"]:
        rows = cur.execute("SELECT * FROM artistes WHERE LOWER(id) = ?", (e["id"].lower(),)).fetchall()
        if rows:
            return rows, "id"
    # 2) nom / id déduit du nom / surnom
    propre = nettoyer_texte(e["nom"])
    cond, params = "LOWER(id) = ? OR LOWER(nom) = ?", [propre.replace(" ", "-"), propre]
    if a_surnom:
        cond += " OR LOWER(surnom) = ?"
        params.append(propre)
    rows = cur.execute(f"SELECT * FROM artistes WHERE {cond}", params).fetchall()
    if rows:
        return rows, "nom"
    # 3) lien
    k = cle_lien(e["lien"])
    if k and k in liens_bd:
        ids = liens_bd[k]
        rows = cur.execute(f"SELECT * FROM artistes WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        return rows, "lien"
    return [], None


marques, deja, introuvables, incoherences = [], [], [], []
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
        incoherences.append(f"'{nom}' apparaît 2 fois dans la liste.")
        continue
    deja_faits.add(art_id)

    if par == "lien":
        incoherences.append(f"'{nom}' retrouvé seulement par son lien : c'est '{art['nom']}' ({art_id}). Vérifie le nom.")

    if e["lien"] and art["lien_fb"]:
        k_fichier, k_bd = cle_lien(e["lien"]), cle_lien(art["lien_fb"])
        if k_fichier and k_bd and k_fichier != k_bd:
            incoherences.append(f"'{nom}' : le lien du fichier ne correspond pas à celui en base ({art['lien_fb']}). Rien modifié.")
            continue

    # Statut : le robot (mode revenus) ne prend que serieux=1 et ancien=0
    if revenu == 1 and (art["serieux"] != 1 or art["ancien"] != 0):
        incoherences.append(
            f"'{art['nom']}' ({art_id}) [{art['page_code']}] : serieux={art['serieux']}, ancien={art['ancien']} "
            f"(le robot ne le publiera comme revenu que s'il est serieux=1 et ancien=0). Marqué quand même."
        )

    if (art["revenu"] or 0) == revenu:
        deja.append(f"{art['nom']} ({art_id}) [{art['page_code']}]")
        continue

    cur.execute("UPDATE artistes SET revenu = ? WHERE id = ?", (revenu, art_id))
    marques.append(f"{art['nom']} ({art_id}) [{art['page_code']}]")

for l in orphelins:
    incoherences.append(f"Lien sans nom au-dessus : {l}")

conn.commit()
conn.close()

# ============================ RAPPORT ============================
mot = "marqué(s) revenu" if revenu == 1 else "retiré(s) des revenus"
print(f"🔁 {len(marques)} artiste(s) {mot} :")
for m in marques:
    print(f"  ✅ {m}")

if deja:
    print(f"\nℹ️ {len(deja)} déjà dans cet état (rien à faire) :")
    for d in deja:
        print(f"  - {d}")

if introuvables:
    print(f"\n🔎 {len(introuvables)} INTROUVABLE(S) dans la base :")
    for n in introuvables:
        print(f"  - {n}")

if incoherences:
    print(f"\n⚠️ {len(incoherences)} incohérence(s) à vérifier :")
    for i in incoherences:
        print(f"  - {i}")

if not (introuvables or incoherences):
    print("\n✅ Aucun problème détecté.")