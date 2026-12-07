import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_LISTE = "ajouter-ecriture.txt"

# ======================= CONFIG =======================
simulation = 0    # 1 = simulation (affiche sans modifier la BD) | 0 = modifie vraiment la BD
# ======================================================

if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")

MOTIF_OCCURRENCES = re.compile(r"\s*\(\d+x\)\s*$", re.IGNORECASE)
COLS_ECRITURE = ("ecriture", "ecriture2", "ecriture3")


def normaliser(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def sans_accents(texte):
    nfkc = normaliser(texte)
    return "".join(
        c for c in unicodedata.normalize("NFKD", nfkc)
        if not unicodedata.combining(c)
    )


def nettoyer_ecriture(texte):
    """Retire le '- ' du début et le '(2x)' éventuel."""
    t = re.sub(r"^\s*-\s+", "", texte).strip()
    t = MOTIF_OCCURRENCES.sub("", t).strip()
    return t


try:
    with open(FICHIER_LISTE, "r", encoding="utf-8-sig") as f:
        lignes = [l.strip() for l in f.readlines() if l.strip()]
except FileNotFoundError:
    raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_LISTE}'")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "ecriture" not in cols:
    conn.close()
    raise SystemExit("❌ La colonne 'ecriture' n'existe pas dans la table artistes.")

if not simulation:
    for col_supp in ("ecriture2", "ecriture3"):
        if col_supp not in cols:
            cur.execute(f"ALTER TABLE artistes ADD COLUMN {col_supp} TEXT DEFAULT '0'")
            cols.append(col_supp)
            print(f"🧱 Colonne '{col_supp}' ajoutée à la table artistes.")

a_surnom = "surnom" in cols
artistes_rows = cur.execute("SELECT * FROM artistes").fetchall()

index_exact = {}
index_sans_acc = {}
ecritures_existantes = {}  # normaliser(ec) -> set(art_id)
par_id = {}

for a in artistes_rows:
    d = dict(a)
    for col_e in COLS_ECRITURE:
        d.setdefault(col_e, "0")
    par_id[d["id"]] = d

    cles = [d["id"], d["nom"]]
    if a_surnom and d.get("surnom"):
        cles.append(d["surnom"])

    for c in cles:
        if c:
            index_exact.setdefault(normaliser(c), set()).add(d["id"])
            index_sans_acc.setdefault(sans_accents(c), set()).add(d["id"])

    for col_e in COLS_ECRITURE:
        val = (d.get(col_e) or "").strip()
        if val and val != "0":
            ecritures_existantes.setdefault(normaliser(val), set()).add(d["id"])

modifies = 0
deja_a_jour = 0
fans_ignores = 0
introuvables = []
incoherences = []

print(f"{'🧪 SIMULATION - ' if simulation else ''}Mise à jour (ecriture / ecriture2 / ecriture3) depuis {FICHIER_LISTE}\n")

for ligne in lignes:
    # Ignore les titres/en-têtes du rapport
    if ligne.startswith(("❌", "⚠️", "📊", "🔍", "📋", "🏷️", "✅", "📄")) and "=" not in ligne:
        continue

    ligne_propre = re.sub(r"^\s*-\s+", "", ligne).strip()

    # Pas de '=' -> c'est un fan, on ignore
    if "=" not in ligne_propre:
        fans_ignores += 1
        continue

    morceaux = [m.strip() for m in ligne_propre.split("=")]
    if any(not m for m in morceaux) or len(morceaux) < 2:
        incoherences.append(f"Ligne incomplète autour de '=' : '{ligne}'")
        continue

    cible_bd = nettoyer_ecriture(morceaux[-1])
    nouvelles_ecritures = [nettoyer_ecriture(m) for m in morceaux[:-1] if nettoyer_ecriture(m)]

    if not nouvelles_ecritures or not cible_bd:
        incoherences.append(f"Impossible de lire la ligne : '{ligne}'")
        continue

    # Recherche de l'artiste en BD
    cle = normaliser(cible_bd)
    slug = re.sub(r"\s+", "-", cle)
    ids_trouves = set(index_exact.get(cle, set())) | set(index_exact.get(slug, set()))

    if not ids_trouves:
        cle_sa = sans_accents(cible_bd)
        slug_sa = re.sub(r"\s+", "-", cle_sa)
        ids_trouves = set(index_sans_acc.get(cle_sa, set())) | set(index_sans_acc.get(slug_sa, set()))

    if not ids_trouves:
        introuvables.append(f"{cible_bd} (pour : {', '.join(nouvelles_ecritures)})")
        print(f"❌ Introuvable en BD : '{cible_bd}'")
        continue

    if len(ids_trouves) > 1:
        details = ", ".join(f"{par_id[i]['nom']} ({i}, {par_id[i]['page_code']})" for i in ids_trouves)
        incoherences.append(f"'{cible_bd}' correspond à plusieurs artistes en BD : {details}. Rien modifié.")
        print(f"🚨 Doublon en BD pour '{cible_bd}' : {details}")
        continue

    art_id = next(iter(ids_trouves))
    art = par_id[art_id]

    # Vérifie si une des écritures appartient déjà à un AUTRE artiste
    conflit = False
    for ec in nouvelles_ecritures:
        autres = ecritures_existantes.get(normaliser(ec), set()) - {art_id}
        if autres:
            noms_autres = ", ".join(f"{par_id[i]['nom']} ({i})" for i in autres)
            incoherences.append(f"'{ec}' est déjà utilisé par : {noms_autres}.")
            conflit = True
    if conflit:
        continue

    # Remplit les cases libres parmi ecriture, ecriture2, ecriture3
    valeurs = [(art.get(col_e) or "0").strip() or "0" for col_e in COLS_ECRITURE]
    deja_norm = {normaliser(v) for v in valeurs if v != "0"}
    changements = []

    for ec in nouvelles_ecritures:
        if normaliser(ec) in deja_norm:
            continue
        case_libre = next((idx for idx, v in enumerate(valeurs) if v == "0"), None)
        if case_libre is None:
            incoherences.append(
                f"'{art['nom']}' ({art_id}) a déjà 3 écritures ({', '.join(valeurs)}) : impossible d'ajouter '{ec}'."
            )
            continue
        valeurs[case_libre] = ec
        deja_norm.add(normaliser(ec))
        changements.append(f"{COLS_ECRITURE[case_libre]}='{ec}'")

    if not changements:
        deja_a_jour += 1
        print(f"ℹ️ Déjà à jour : {art['nom']} ({art_id})")
        continue

    if not simulation:
        cur.execute(
            "UPDATE artistes SET ecriture = ?, ecriture2 = ?, ecriture3 = ? WHERE id = ?",
            (valeurs[0], valeurs[1], valeurs[2], art_id),
        )

    for col_e, v in zip(COLS_ECRITURE, valeurs):
        art[col_e] = v
        if v != "0":
            ecritures_existantes.setdefault(normaliser(v), set()).add(art_id)

    modifies += 1
    print(f"✅ {art['nom']} ({art_id}) [{art['page_code']}] : {', '.join(changements)}")

if not simulation:
    conn.commit()
conn.close()

# ============================ BILAN ============================
print("\n" + "=" * 55)
print(f"🎉 {modifies} artiste(s) {'qui seraient mis à jour' if simulation else 'mis à jour'}.")
print(f"🙅 {fans_ignores} fan(s) ignoré(s) (lignes sans '=').")
if deja_a_jour:
    print(f"ℹ️ {deja_a_jour} déjà à jour.")

if introuvables:
    print(f"\n❌ INTROUVABLES EN BD ({len(introuvables)}) :")
    for msg in introuvables:
        print(f"   - {msg}")

if incoherences:
    print(f"\n⚠️ INCOHÉRENCES ({len(incoherences)}) :")
    for inc in incoherences:
        print(f"   - {inc}")