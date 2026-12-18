import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
PAGE_CODE = 0         # 0 = toutes les pages | ou ex: "bmfr", "bmbj"
ECRASE_EXISTANT = 0   # 0 = remplit uniquement les vides (garde tes modifs manuelles) | 1 = réécrit tout
simulation = 0        # 1 = simulation (affiche sans modifier) | 0 = écrit dans bm.db
# ======================================================

if ECRASE_EXISTANT not in (0, 1):
    raise SystemExit("❌ 'ECRASE_EXISTANT' doit valoir 0 ou 1.")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 0 ou 1.")

page_filtre = None if PAGE_CODE in (0, None, "", "0") else str(PAGE_CODE).strip()

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
if "nom_a_afficher" not in cols:
    if simulation == 0:
        cur.execute("ALTER TABLE artistes ADD COLUMN nom_a_afficher TEXT DEFAULT ''")
        conn.commit()
    print("🧱 Colonne 'nom_a_afficher' ajoutée à la table artistes.\n")

a_ecriture = "ecriture" in cols
a_jamais = "jamais" in cols

clauses = []
params = []
if a_jamais:
    clauses.append("COALESCE(jamais, 0) = 0")
if page_filtre:
    clauses.append("LOWER(page_code) = LOWER(?)")
    params.append(page_filtre)

where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
artistes = cur.execute(f"SELECT * FROM artistes {where_sql} ORDER BY page_code ASC, nom ASC", params).fetchall()

depuis_ecriture = []
depuis_nom = []
deja_remplis = 0

for art in artistes:
    actuel = (art["nom_a_afficher"] or "").strip() if "nom_a_afficher" in cols else ""
    if actuel and actuel != "0" and ECRASE_EXISTANT == 0:
        deja_remplis += 1
        continue

    ecriture = (art["ecriture"] or "").strip() if a_ecriture else ""
    nom = (art["nom"] or "").strip()

    if ecriture and ecriture != "0":
        valeur = ecriture
        source = "ecriture"
        depuis_ecriture.append(f"{art['id']} [{art['page_code']}] -> '{valeur}' (depuis ecriture)")
    else:
        valeur = nom
        source = "nom"
        depuis_nom.append(f"{art['id']} [{art['page_code']}] -> '{valeur}' (depuis nom)")

    if simulation == 0 and valeur:
        cur.execute("UPDATE artistes SET nom_a_afficher = ? WHERE id = ?", (valeur, art["id"]))

if simulation == 0:
    conn.commit()
conn.close()

mode_txt = "🧪 SIMULATION — " if simulation == 1 else ""
cible_txt = f"Page : {page_filtre}" if page_filtre else "Toutes les pages"
print(f"{mode_txt}Mise à jour de 'nom_a_afficher' ({cible_txt})\n")

print(f"✍️ Remplis depuis 'ecriture' ({len(depuis_ecriture)}) :")
for x in depuis_ecriture[:30]:
    print(f"  + {x}")
if len(depuis_ecriture) > 30:
    print(f"  ... et {len(depuis_ecriture) - 30} autre(s)")

print(f"\n👤 Remplis depuis 'nom' ({len(depuis_nom)}) :")
for x in depuis_nom[:30]:
    print(f"  + {x}")
if len(depuis_nom) > 30:
    print(f"  ... et {len(depuis_nom) - 30} autre(s)")

print(f"\n⏭️ Déjà renseignés (conservés) : {deja_remplis}")
print(f"✅ Terminé : {len(depuis_ecriture) + len(depuis_nom)} artiste(s) mis à jour.")