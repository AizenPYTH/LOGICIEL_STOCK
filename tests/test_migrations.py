

def test_v19_rattrape_une_base_deja_en_service(tmp_path):
    """Base en version 18 sans les ajouts récents (historique des prix, assistant, nom de palette, poste) :
    la mise à jour les crée sans toucher aux données."""
    import sqlite3

    from stock import db, migrations
    chemin = tmp_path / "s.db"
    db.initialiser(chemin)
    c = sqlite3.connect(chemin)
    c.execute("INSERT INTO lots (code, fournisseur, date_reception, cree_le) VALUES ('LOT-500', 'Foxway', '2026-01-01', '2026-01-01')")
    c.execute("DROP TABLE prix_historique")
    c.execute("DROP TABLE assistant_usage")
    c.execute("ALTER TABLE lots DROP COLUMN nom")
    c.execute("ALTER TABLE impressions DROP COLUMN poste")
    c.execute("PRAGMA user_version = 18")
    c.commit()
    c.close()
    db.initialiser(chemin)              # comme au démarrage du logiciel
    c = db.connecter(chemin)
    assert c.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"prix_historique", "assistant_usage"} <= tables
    assert "nom" in {r[1] for r in c.execute("PRAGMA table_info(lots)")}
    assert "poste" in {r[1] for r in c.execute("PRAGMA table_info(impressions)")}
    assert c.execute("SELECT fournisseur FROM lots WHERE code = 'LOT-500'").fetchone()[0] == "Foxway"
    c.close()
