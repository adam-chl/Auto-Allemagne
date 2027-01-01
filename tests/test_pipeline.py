from datetime import date
from email.message import EmailMessage
from pathlib import Path

import yaml

from autoimport.catalog import Catalogue
from autoimport.emails import annonces_depuis_message
from autoimport.fees import malus_import, calculer_frais, prix_cheval
from autoimport.listing import Listing, completer
from autoimport.pricing import BasePrixFR
from autoimport.scoring import evaluer

RACINE = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((RACINE / "config.yaml").read_text(encoding="utf-8"))
CAT = Catalogue()


def mk(titre, texte, pays="DE", source="mobile.de"):
    return completer(Listing(source=source, pays=pays, titre=titre, texte=texte, url="https://suchen.mobile.de/fahrzeuges/details.html?id=123456789"))


def carte(titre, prix, ez, km, kw, carbu, extra=""):
    return f"""<table><tr><td><a href="https://suchen.mobile.de/fahrzeuge/details.html?id={abs(hash(titre)) % 10**9}">
      <img src="x.jpg"></a></td><td><a href="https://suchen.mobile.de/fahrzeuge/details.html?id={abs(hash(titre)) % 10**9}">{titre}</a>
      <p>{prix} €</p><p>EZ {ez} · {km} km · {kw} kW ({round(kw*1.36)} PS) · {carbu}</p><p>{extra}</p></td></tr></table>"""


def email_mobile(cartes):
    m = EmailMessage()
    m["From"] = "Suchauftrag <noreply@service.mobile.de>"
    m["Subject"] = "Neue Angebote für Ihre Suche"
    m.set_content("voir version html")
    m.add_alternative("<html><body><h1>Neue Fahrzeuge</h1>" + "".join(cartes) +
                      '<a href="https://mobile.de/abmelden">Abmelden</a></body></html>', subtype="html")
    return m


def test_extraction_champs():
    l = mk("VW Golf 1.6 TDI Comfortline", "7.490 € EZ 05/2016 · 142.000 km · 81 kW (110 PS) · Diesel · Schaltgetriebe")
    assert (l.prix, l.km, l.annee, l.kw, l.carburant, l.boite) == (7490, 142000, 2016, 81, "diesel", "manuelle")


def test_identification_moteurs():
    g7 = CAT.identifier(mk("VW Golf 1.6 TDI", "EZ 05/2016 81 kW Diesel"))
    assert g7.modele_id == "golf7" and g7.moteur["id"] == "1.6-tdi" and g7.moteur["verdict"] == "ok"
    g6 = CAT.identifier(mk("VW Golf VI 1.4 TSI", "EZ 05/2011 90 kW Benzin"))
    assert g6.modele_id == "golf6" and g6.moteur["verdict"] == "eviter"
    bmw = CAT.identifier(mk("BMW 118d Advantage", "EZ 03/2013 105 kW Diesel"))
    assert bmw.modele_id == "serie1" and bmw.moteur["id"] == "n47"
    bmw2 = CAT.identifier(mk("BMW 116d Sport Line", "EZ 03/2017 85 kW Diesel"))
    assert bmw2.moteur["id"] == "b37-116d"
    clio = CAT.identifier(mk("Renault Clio IV TCe 120 EDC", "EZ 2015 87 kW Benzin", source="autoscout24.de"))
    assert clio.modele_id == "clio4" and clio.moteur["verdict"] == "eviter"
    a = CAT.identifier(mk("Mercedes-Benz A 180 CDI Urban", "EZ 06/2014 80 kW Diesel"))
    assert a.modele_id == "classe_a" and a.moteur["id"] == "a180d"
    polo = CAT.identifier(mk("VW Polo 1.2 TSI Highline", "EZ 2016 66 kW Benzin"))
    assert polo.moteur["id"] == "1.2-tsi-ea211"
    assert CAT.identifier(mk("VW Polo 1.2 TSI", "EZ 2012 77 kW Benzin")).moteur["verdict"] == "eviter"


def test_drapeaux_rouges():
    a = CAT.analyser_texte(mk("Golf", "Motorschaden, nur Export"))
    assert "motorschaden" in a.drapeaux and "export" in a.drapeaux
    b = CAT.analyser_texte(mk("Golf", "unfallfrei, kein Unfall, Scheckheft gepflegt, Navi, Sitzheizung"))
    assert b.drapeaux == [] and "Carnet d'entretien suivi" in b.positifs and "GPS" in b.options


def test_malus():
    assert malus_import(160, 2014) == 0                        # avant 2015 : rien
    assert malus_import(99, 2016) == 0                         # sous le seuil
    assert 0 < malus_import(150, 2017, aujourd_hui=date(2026, 12, 1)) < 1373


def test_frais_drancy():
    mot = {"cv": 5, "co2": 99}
    f = calculer_frais(CFG, "DE", mot, 2016)
    assert f.lignes["Carte grise (5 CV)"] == round(5 * prix_cheval(CFG["acheteur"], 2016) + 13.76)  # tarif du jour
    assert 900 < f.total < 1300


def test_email_bout_en_bout(tmp_path):
    msg = email_mobile([
        carte("VW Golf 1.6 TDI Comfortline", "6.990", "05/2016", "142.000", 81, "Diesel", "Scheckheft, Navi, PDC, unfallfrei"),
        carte("VW Golf 1.4 TSI Highline", "5.990", "04/2011", "120.000", 90, "Benzin"),
        carte("BMW 116d", "9.900", "02/2017", "180.000", 85, "Diesel"),
        carte("Renault Clio 1.5 dCi 90", "4.200", "06/2016", "110.000", 66, "Diesel", "Motorschaden"),
    ])
    source, annonces = annonces_depuis_message(msg)
    assert source == "mobile.de" and len(annonces) == 4
    base = BasePrixFR(tmp_path / "p.csv")
    evs = {a.titre: evaluer(a, CAT, CFG, base) for a in annonces}
    golf = evs["VW Golf 1.6 TDI Comfortline"]
    assert golf.retenue, golf.raisons_rejet
    assert golf.marge > 500 and "GPS" in golf.analyse.options
    assert not evs["VW Golf 1.4 TSI Highline"].retenue
    assert not evs["BMW 116d"].retenue                       # 180 000 km
    assert not evs["Renault Clio 1.5 dCi 90"].retenue        # drapeau rouge


def test_base_prix_prend_le_relais(tmp_path):
    from autoimport.pricing import estimer
    base = BasePrixFR(tmp_path / "p.csv")
    m = CAT.modeles["golf7"]
    mot = next(x for x in m["moteurs"] if x["id"] == "1.6-tdi")
    depart = estimer(CAT.cfg, base, "golf7", m, mot, 2016, 130000)
    for i in range(6):
        base.ajouter("golf7", "1.6-tdi", 2016, 130000, 9000 + i * 100, "leboncoin", f"u{i}")
    marche = estimer(CAT.cfg, base, "golf7", m, mot, 2016, 130000)
    assert depart.methode == "estimation de départ"
    assert marche.methode.startswith("marché") and 9000 <= marche.prix <= 9600


def test_klimaautomatik_nest_pas_une_boite_auto():
    l = mk("VW Polo 1.4 TDI", "EZ 2016 66 kW Diesel Klimaautomatik Schaltgetriebe")
    assert l.boite == "manuelle"
    assert "Boîte auto" not in CAT.analyser_texte(l).options


def test_modeles_ajoutes():
    y = CAT.identifier(mk("Toyota Yaris 1.5 Hybrid Comfort", "EZ 2016 74 kW Hybrid (Benzin/Elektro)"))
    assert y.modele_id == "yaris3_hybride" and y.moteur["verdict"] == "ok"
    o = CAT.identifier(mk("Skoda Octavia Combi 1.6 TDI", "EZ 2016 81 kW Diesel"))
    assert o.modele_id == "octavia3" and o.moteur["id"] == "1.6-tdi"
    a = CAT.identifier(mk("Audi A3 Sportback 2.0 TDI", "EZ 2014 110 kW Diesel"))
    assert a.modele_id == "audi_a3"


def test_annonce_collee_dans_telegram(tmp_path):
    from autoimport.main import annonce_depuis_texte
    from autoimport.telegram import formater_analyse
    l = annonce_depuis_texte("Volkswagen Golf 1.6 TDI Comfortline\n6.990 €\nEZ 05/2016, 142.000 km, 81 kW (110 PS), Diesel, Navi\n"
                             "https://suchen.mobile.de/fahrzeuge/details.html?id=412345678")
    assert (l.pays, l.prix, l.km, l.annee, l.kw, l.source) == ("DE", 6990, 142000, 2016, 81, "suchen.mobile.de")
    ev = evaluer(l, CAT, CFG, BasePrixFR(tmp_path / "p.csv"))
    assert ev.retenue and "rentable" in formater_analyse(ev.to_dict())
    l2 = annonce_depuis_texte("BMW 118d 2013 150000 km 105 kW Diesel 6900 €")
    assert "N47" in formater_analyse(evaluer(l2, CAT, CFG, BasePrixFR(tmp_path / "p.csv")).to_dict())


def test_auris():
    a = CAT.identifier(mk("Toyota Auris 1.8 Hybrid Edition", "EZ 2015 100 kW Hybrid"))
    assert a.modele_id == "auris_hybride" and a.moteur["id"] == "hybride-136"


def test_break_et_societe_exclus(tmp_path):
    base = BasePrixFR(tmp_path / "p.csv")
    for titre in ["VW Golf VII Variant 1.6 TDI", "Renault Clio IV Grandtour dCi 90", "Renault Clio 1.5 dCi utilitaire 2 places",
                  "Skoda Octavia Combi 1.6 TDI", "VW Golf Sportsvan 1.6 TDI"]:
        ev = evaluer(mk(titre, "7.000 € EZ 05/2016 · 120.000 km · 81 kW · Diesel"), CAT, CFG, base)
        assert not ev.retenue


def test_finition_et_revente():
    l = mk("VW Golf 1.6 TDI Highline DSG", "EZ 2016 81 kW Diesel")
    m = CAT.modeles["golf7"]
    assert CAT.finition(m, l).startswith("Highline")
    niveau, textes = CAT.revente(m, l)
    assert niveau == "facile"
    assert CAT.revente(CAT.modeles["octavia3"], mk("Skoda Octavia 1.6 TDI", ""))[0] == "lente"
    assert CAT.finition(CAT.modeles["serie1"], mk("BMW 116i M Sport", "")) == "M Sport"


def test_photo_email_ignore_logo():
    from bs4 import BeautifulSoup
    from autoimport.emails import _photo
    b = BeautifulSoup('<div><img src="https://x.de/logo.png"><img src="https://x.de/p.jpg" width="1" height="1">'
                      '<img src="https://img.x.de/abc/640x480.jpg"></div>', "html.parser")
    assert _photo(b) == "https://img.x.de/abc/640x480.jpg"


def test_cylindree_departage_moteurs():
    from autoimport.catalog import Catalogue
    from autoimport.listing import Listing
    cat = Catalogue()
    l = Listing(source="x", pays="BE", titre="Volkswagen Golf 1.0 TSI BMT Comfortline", prix=6800, km=79000,
                annee=2018, kw=81, carburant="essence")
    m = cat.identifier(l)
    assert m.moteur["id"] == "1.0-tsi"


def test_nouveaux_modeles_et_utilitaires():
    from autoimport.catalog import Catalogue
    from autoimport.listing import Listing
    cat = Catalogue()
    l = Listing(source="x", pays="BE", titre="Renault Clio III 1.2 16V", prix=2500, km=120000, annee=2011, kw=55, carburant="essence")
    assert cat.identifier(l).modele_id == "clio3"
    l = Listing(source="x", pays="DE", titre="Renault Clio 1.5 dCi", prix=6000, km=100000, annee=2015, kw=66, carburant="diesel")
    assert cat.identifier(l).modele_id == "clio4"
    l = Listing(source="x", pays="DE", titre="Mercedes-Benz Vito 110 CDI Lang", prix=7000, km=120000, annee=2013, kw=70, carburant="diesel")
    assert cat.identifier(l).moteur["id"] == "vt-639-om651"
    # « utilitaire 2 places » n'est pas un drapeau rouge sur un Kangoo, mais l'est sur une Clio
    kg = Listing(source="x", pays="BE", titre="Renault Kangoo Express 1.5 dCi utilitaire 2 places", prix=4000, km=120000, annee=2015, kw=66, carburant="diesel")
    assert not cat.analyser_texte(kg).drapeaux and not cat.carrosserie_exclue(kg)
    cl = Listing(source="x", pays="BE", titre="Renault Clio 1.5 dCi société 2 places", prix=4000, km=120000, annee=2015, kw=66, carburant="diesel")
    assert cat.carrosserie_exclue(cl)


def test_clio3_seulement_en_belgique():
    from autoimport.catalog import Catalogue
    from autoimport.listing import Listing
    from autoimport.scoring import evaluer
    import yaml
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config.yaml").read_text(encoding="utf-8"))
    l = Listing(source="x", pays="DE", titre="Renault Clio III 1.2 16V", prix=2500, km=120000, annee=2011, kw=55, carburant="essence")
    ev = evaluer(l, Catalogue(), cfg, None)
    assert any("seulement en BE" in r for r in ev.raisons_rejet)


def test_carte_grise_plus_de_10_ans_et_2027():
    from datetime import date
    from autoimport.fees import prix_cheval
    a = {"prix_cheval_fiscal": 68.95, "prix_cheval_fiscal_a_partir_de": {"2027-01-01": 71.95}, "reduction_plus_de_10_ans": 0.5}
    assert prix_cheval(a, 2018, date(2026, 12, 26)) == 68.95
    assert prix_cheval(a, 2014, date(2026, 12, 26)) == 68.95 / 2
    assert prix_cheval(a, 2018, date(2027, 1, 2)) == 71.95
    assert prix_cheval(a, 2016, date(2027, 1, 2)) == 71.95 / 2


def test_clio5_megane4():
    from autoimport.listing import Listing
    def l(t, a, kw, c):
        return Listing(source="t", pays="DE", titre=t, prix=8000, km=90000, annee=a, kw=kw, carburant=c, boite=None,
                       vendeur=None, texte=t, url="")
    assert CAT.identifier(l("Renault Clio V TCe 100 Zen", 2020, 74, "essence")).modele_id == "clio5"
    assert CAT.identifier(l("Renault Clio 0.9 TCe 90 Limited", 2019, 66, "essence")).modele_id == "clio4"
    assert CAT.identifier(l("Renault Megane 1.5 Blue dCi 115", 2019, 85, "diesel")).modele_id == "megane4"
    assert CAT.carrosserie_exclue(l("Renault Megane Grandtour 1.5 dCi", 2018, 81, "diesel"))
