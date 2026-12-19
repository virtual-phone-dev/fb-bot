import sqlite3

DB_PATH = "bm.db"

def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    a_nom_aff = "nom_a_afficher" in cols
    a_id_fb = "id_page_fb" in cols

    if not a_nom_aff and not a_id_fb:
        print("✨ Les colonnes 'nom_a_afficher' et 'id_page_fb' n'existent déjà plus dans la table 'artistes'. Rien à faire.")
        conn.close()
        return

    print("🔄 Nettoyage de la table 'artistes' en cours...")

    colonnes_a_garder = [c for c in cols if c not in ("nom_a_afficher", "id_page_fb")]
    cols_sql = ", ".join(f'"{c}"' for c in colonnes_a_garder)

    try:
        cur.execute("BEGIN TRANSACTION;")
        
        # Récupère la structure exacte des colonnes à garder
        info_cols = cur.execute("PRAGMA table_info(artistes)").fetchall()
        col_definitions = []
        for col_info in info_cols:
            c_name = col_info[1]
            c_type = col_info[2]
            c_notnull = "NOT NULL" if col_info[3] == 1 else ""
            c_def = f"DEFAULT {repr(col_info[4])}" if col_info[4] is not None else ""
            c_pk = "PRIMARY KEY" if col_info[5] > 0 else ""
            
            if c_name not in ("nom_a_afficher", "id_page_fb"):
                col_definitions.append(f'"{c_name}" {c_type} {c_pk} {c_notnull} {c_def}'.strip())

        cur.execute("ALTER TABLE artistes RENAME TO artistes_old;")
        cur.execute(f"CREATE TABLE artistes ({', '.join(col_definitions)});")
        cur.execute(f"INSERT INTO artistes ({cols_sql}) SELECT {cols_sql} FROM artistes_old;")
        cur.execute("DROP TABLE artistes_old;")
        
        conn.commit()
        print("✅ Suppression réussie ! Base de données nettoyée avec succès.")
    except Exception as e:
        conn.rollback()
        print(f"❌ Erreur : {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    main()