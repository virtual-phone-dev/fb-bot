import sqlite3

DB_PATH = "bm.db"

# ======================= CONFIG =======================
ancien_id = "fils-du-roi-officiel"    # l'ID actuel en BD à remplacer
nouvel_id = "fils-du-roi"             # le nouvel ID propre
nouveau_nom = "fils du roi"           # le nom officiel
nouvelle_ecriture = "fils du roi officiel"  # l'écriture Facebook
# ======================================================

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

# Vérifie que l'artiste existe bien
art = cur.execute("SELECT * FROM artistes WHERE id = ?", (ancien_id,)).fetchone()
if not art:
    conn.close()
    raise SystemExit(f"❌ Artiste avec l'id '{ancien_id}' introuvable dans artistes.")

# Vérifie que le nouvel ID n'est pas déjà pris par quelqu'un d'autre
collision = cur.execute("SELECT 1 FROM artistes WHERE id = ? AND id != ?", (nouvel_id, ancien_id)).fetchone()
if collision:
    conn.close()
    raise SystemExit(f"❌ Le nouvel id '{nouvel_id}' existe déjà pour un autre artiste !")

# 1. Détection des tables de phrases existantes (phrases, p_pt, p_mg, etc.)
tables_ph = [
    r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    if r[0] == "phrases" or r[0].startswith("p_")
]

# 2. Détection des autres tables contenant 'artiste_id'
tables_avec_art_id = []
for (t,) in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
    if t in ("artistes", "sqlite_sequence"):
        continue
    cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
    if "artiste_id" in cols:
        tables_avec_art_id.append(t)

print(f"🔄 Correction en cours : '{ancien_id}' -> '{nouvel_id}'\n")

# 3. Renommage des contenus et de leurs phrases
contenus = cur.execute("SELECT id FROM contenus WHERE artiste_id = ?", (ancien_id,)).fetchall()
total_phrases_modifiees = 0

for ct in contenus:
    vieux_ct_id = ct["id"]
    nouveau_ct_id = vieux_ct_id.replace(ancien_id, nouvel_id, 1)

    # Renomme les phrases liées dans chaque table de phrases (p_pt, phrases...)
    for t_ph in tables_ph:
        phrases_liees = cur.execute(
            f'SELECT id FROM "{t_ph}" WHERE id LIKE ?', (f"{vieux_ct_id}-ph%",)
        ).fetchall()
        for ph in phrases_liees:
            vieux_ph_id = ph["id"]
            nouveau_ph_id = vieux_ph_id.replace(vieux_ct_id, nouveau_ct_id, 1)
            cur.execute(
                f'UPDATE "{t_ph}" SET id = ? WHERE id = ?',
                (nouveau_ph_id, vieux_ph_id)
            )
            total_phrases_modifiees += 1

    # Renomme le contenu
    cur.execute("UPDATE contenus SET id = ? WHERE id = ?", (nouveau_ct_id, vieux_ct_id))
    print(f"   🎬 Contenu renommé : {vieux_ct_id} -> {nouveau_ct_id}")

# 4. Met à jour artiste_id dans les autres tables (contenus, photos_stars...)
for t in tables_avec_art_id:
    cur.execute(f'UPDATE "{t}" SET artiste_id = ? WHERE artiste_id = ?', (nouvel_id, ancien_id))

# 5. Met à jour la table artistes
cols_artistes = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
updates = [
    "id = ?",
    "nom = ?",
]
valeurs = [nouvel_id, nouveau_nom]

if "ecriture" in cols_artistes:
    updates.append("ecriture = ?")
    valeurs.append(nouvelle_ecriture)

if "surnom" in cols_artistes:
    updates.append("surnom = ?")
    valeurs.append(nouveau_nom)

if "dernier_contenu_id" in cols_artistes and art["dernier_contenu_id"]:
    nv_dernier = art["dernier_contenu_id"].replace(ancien_id, nouvel_id, 1)
    updates.append("dernier_contenu_id = ?")
    valeurs.append(nv_dernier)

valeurs.append(ancien_id)
sql_art = f"UPDATE artistes SET {', '.join(updates)} WHERE id = ?"
cur.execute(sql_art, tuple(valeurs))

conn.commit()
conn.close()

print(f"\n✅ Terminé avec succès !")
print(f"   👤 Artiste   : '{nouveau_nom}' (id: '{nouvel_id}' | écriture: '{nouvelle_ecriture}')")
print(f"   🎬 Contenus  : {len(contenus)} renommé(s)")
print(f"   💬 Phrases   : {total_phrases_modifiees} renommée(s) dans les tables ({', '.join(tables_ph)})")