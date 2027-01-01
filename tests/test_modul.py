#!/usr/bin/env python3
"""Tests fuer family-health gegen ein echtes webtrees (siehe umgebung.py). Aufruf: python3 tests/test_modul.py

Kern ist der Leck-Test: jede Erkrankung in testbaum.ged traegt ein Markerwort. Jedes Konto ruft Seite und JSON ab -
genau die Marker seiner Blutsverwandten (und der seiner minderjaehrigen Kinder) duerfen darin stehen, kein anderer.
"""
import re
import sys
import unicodedata
import unittest

import umgebung

U = None


def setUpModule():
    global U
    U = umgebung.Umgebung().aufbauen()


def tearDownModule():
    if U:
        U.abbauen()


MARKER = ["Markertodesursache", "Markermutter", "Markerschwager", "Markernichte", "Markerpartnervater", "Markerfremd", "Markeradoptiert"]

# Konto -> sichtbare Marker. Paul (I3): Todesursache des Vaters, Mutter, Nichte (Annas Tochter), ueber sein Kind unter 18 der Vater seiner Partnerin; nicht der
# Schwager, nicht das Adoptivkind, nicht der Fremde. Anna (I4): Vater, Mutter, ihre (erwachsene) Tochter; ihr Mann nicht.
# Fritz (I12) nur sich selbst. admin hat keine Person - auch er sieht nichts.
SICHTBAR = {
    "mitglied": {"Markertodesursache", "Markermutter", "Markernichte", "Markerpartnervater"},
    "bearbeiter": {"Markertodesursache", "Markermutter", "Markernichte"},
    "verwalter": {"Markerfremd"},
    "admin": set(),
}


def personenseite(sitzung, xref):
    # webtrees leitet /individual/<xref> auf die Adresse mit dem Namen um.
    antwort = sitzung._senden(umgebung.urllib.request.Request(sitzung.url(f"/tree/testbaum/individual/{xref}")))
    if antwort.umleitung:
        antwort = sitzung._senden(umgebung.urllib.request.Request(umgebung.urllib.parse.urljoin(sitzung.basis, antwort.umleitung)))
    return antwort


def grade(antwort):
    return {e["illness"]: e["degree"] for e in antwort.json["illnesses"]}


class ModulTest(unittest.TestCase):
    def test_kein_leck(self):
        for konto, sichtbar in SICHTBAR.items():
            s = U.sitzung(konto)
            for antwort in (s.get("List", "testbaum"), s.get("Illnesses", "testbaum")):
                self.assertEqual(200, antwort.status, (konto, antwort))
                for marker in MARKER:
                    if marker in sichtbar:
                        self.assertIn(marker, antwort.text, (konto, marker))
                    else:
                        self.assertNotIn(marker, antwort.text, (konto, marker))

    def test_gast_sieht_nichts(self):
        for antwort in (U.sitzung().get("List", "testbaum"), U.sitzung().get("Illnesses", "testbaum")):
            self.assertNotEqual(200, antwort.status)
            for marker in MARKER:
                self.assertNotIn(marker, antwort.text)

    def test_webtrees_selbst_zeigt_es_mitgliedern_nicht(self):
        seite = U.sitzung("mitglied")._senden(umgebung.urllib.request.Request(U.sitzung().url("/tree/testbaum/individual/I2")))
        self.assertNotIn("Markermutter", seite.text)

    def test_grade(self):
        # Vater (Todesursache) und Mutter 1, Nichte 2; Vater der Partnerin: 2. Grad zum Kind (Grossvater)
        self.assertEqual({"Markertodesursache": 1, "Markermutter": 1, "Markernichte": 2, "Markerpartnervater": 2},
                         grade(U.sitzung("mitglied").get("Illnesses", "testbaum")))
        # Anna: Vater 1, Mutter 1, Tochter 1
        self.assertEqual({"Markertodesursache": 1, "Markermutter": 1, "Markernichte": 1}, grade(U.sitzung("bearbeiter").get("Illnesses", "testbaum")))

    def test_grenze_nach_grad(self):
        admin = U.sitzung("admin")
        try:
            admin.formular("Admin", {"max_degree": "1"})
            self.assertEqual({"Markertodesursache": 1, "Markermutter": 1},
                             grade(U.sitzung("mitglied").get("Illnesses", "testbaum")))
        finally:
            admin.formular("Admin", {"max_degree": "0"})

    def test_katalog(self):
        admin = U.sitzung("admin")
        seite = admin.get("Admin").text
        # Startliste in der Sprache des Servers, Namen aus dem Baum ohne Kategorie zum Aufnehmen angeboten
        self.assertIn('value="Brustkrebs"', seite)
        self.assertIn('value="Markermutter"', seite)
        self.assertIn('value="Markertodesursache"', seite)
        katalog = U.sitzung("mitglied").get("Catalog", "testbaum").json
        self.assertIn({"id": "cancer", "name": "Krebs"}, katalog["categories"])
        self.assertIn({"name": "Brustkrebs", "category": "cancer", "icd": "C50"}, katalog["illnesses"])
        # Ohne Kategorie: "Sonstiges"
        self.assertEqual("other", self._kategorie("Markermutter"))
        try:
            felder = {"catalog_form": "1", "max_degree": "0",
                      "entries[0][name]": "Markermutter", "entries[0][category]": "metabolic", "entries[0][icd]": "e11",
                      "entries[1][name]": "Brustkrebs", "entries[1][category]": "cancer", "entries[1][icd]": "C50", "entries[1][delete]": "1",
                      "entries[2][name]": "markermutter", "entries[2][category]": "cancer",
                      "entries[3][name]": "Kaputt", "entries[3][category]": "unbekannt",
                      "entries[4][name]": "Ohne Kategorie", "entries[4][category]": ""}
            self.assertIn(admin.formular("Admin", felder).status, (302, 303))
            namen = {e["name"]: e for e in U.sitzung("mitglied").get("Catalog", "testbaum").json["illnesses"]}
            # Gross geschriebener ICD-Code, Doppelte (ohne Ruecksicht auf Gross/klein), unbekannte Kategorie und leere
            # Kategorie fallen weg; geloeschte Zeile auch.
            self.assertEqual({"Markermutter": {"name": "Markermutter", "category": "metabolic", "icd": "E11"}}, namen)
            self.assertEqual("metabolic", self._kategorie("Markermutter"))
            # Formular ohne Katalog (nur Grad) laesst den Katalog stehen
            admin.formular("Admin", {"max_degree": "0"})
            self.assertEqual(1, len(U.sitzung("mitglied").get("Catalog", "testbaum").json["illnesses"]))
        finally:
            umgebung.sql("DELETE FROM wt_module_setting WHERE module_name='_family-health_' AND setting_name='catalog'")

    def test_katalog_umbenennen(self):
        admin = U.sitzung("admin")
        vorher = umgebung.sql("SELECT i_id, i_gedcom FROM wt_individuals WHERE i_id IN ('I1', 'I2')")
        letzte = umgebung.sql("SELECT COALESCE(MAX(change_id), 0) FROM wt_change")[0][0]

        def zurueck():
            for xref, gedcom in vorher:
                umgebung.sql("UPDATE wt_individuals SET i_gedcom = ? WHERE i_id = ?", gedcom, xref)
            umgebung.sql("DELETE FROM wt_change WHERE change_id > ?", letzte)
            umgebung.sql("DELETE FROM wt_module_setting WHERE module_name='_family-health_' AND setting_name='catalog'")

        self.addCleanup(zurueck)

        def gedcom(xref):
            return umgebung.sql("SELECT i_gedcom FROM wt_individuals WHERE i_id = ?", xref)[0][0]

        # Namen in Gebrauch: Anzahl Personen und Link in die Suche fuer den Dialog
        seite = admin.get("Admin").text
        self.assertIn('data-original="Markermutter" data-count="1"', seite)
        # ...und als Zahl, die auf genau diese Personen fuehrt (nur fuer Admins)
        self.assertIn("AdminIllness", seite)
        self.assertIn('data-sort="1"', seite)
        personen = admin.get("AdminIllness", name="markermutter")
        self.assertEqual(200, personen.status)
        self.assertIn("Maria", personen.text)
        self.assertNotIn("Theodor", personen.text)
        self.assertNotEqual(200, U.sitzung("verwalter").get("AdminIllness", name="markermutter").status)
        self.assertIn("Niemand hat diese Erkrankung.", admin.get("AdminIllness", name="gibtsnicht").text)
        # Eine Liste, alphabetisch - die Namen ohne Katalogeintrag markiert dazwischen
        zeilen = re.findall(r'<tr( class="table-warning")?><td><input type="hidden" name="entries\[\d+\]\[original\]" value="([^"]*)"', seite)
        namen = [name for _, name in zeilen]
        ohne_akzent = lambda n: "".join(z for z in unicodedata.normalize("NFKD", n.lower()) if not unicodedata.combining(z))
        self.assertEqual(sorted(namen, key=ohne_akzent), namen)
        self.assertIn((' class="table-warning"', "Markermutter"), zeilen)

        # Nur im Katalog: die Personen behalten den alten Namen
        nur_katalog = {"catalog_form": "1", "max_degree": "0", "rename_individuals": "0",
                       "entries[0][original]": "Markermutter", "entries[0][name]": "Markermutter3", "entries[0][category]": "cancer"}
        self.assertIn(admin.formular("Admin", nur_katalog).status, (302, 303))
        self.assertIn("1 FACT Markermutter\n", gedcom("I2"))

        # Bei allen Personen: Erkrankung und Todesursache; in einen vorhandenen Namen bleibt dessen Eintrag
        felder = {"catalog_form": "1", "max_degree": "0", "rename_individuals": "1",
                  "entries[0][original]": "Markermutter", "entries[0][name]": "Markerneu", "entries[0][category]": "other",
                  "entries[1][original]": "Markertodesursache", "entries[1][name]": "Markerneu2", "entries[1][category]": "lung",
                  "entries[2][original]": "Markerneu", "entries[2][name]": "Markerneu", "entries[2][category]": "cancer", "entries[2][icd]": "C50"}
        self.assertIn(admin.formular("Admin", felder).status, (302, 303))
        self.assertIn("1 FACT Markerneu\n2 TYPE", gedcom("I2"))
        self.assertIn("2 CAUS Markerneu2", gedcom("I1"))
        self.assertNotIn("Markertodesursache", gedcom("I1"))
        namen = {e["name"]: e for e in U.sitzung("mitglied").get("Catalog", "testbaum").json["illnesses"]}
        self.assertEqual({"name": "Markerneu", "category": "cancer", "icd": "C50"}, namen["Markerneu"])
        self.assertEqual("lung", namen["Markerneu2"]["category"])
        self.assertIn("Personen: 1", admin.get("Admin").text)

    def test_kategorien(self):
        admin = U.sitzung("admin")

        def zurueck():
            umgebung.sql("DELETE FROM wt_module_setting WHERE module_name='_family-health_' AND setting_name IN ('catalog', 'categories')")

        self.addCleanup(zurueck)

        def kategorien():
            return {k["id"]: k["name"] for k in U.sitzung("mitglied").get("Catalog", "testbaum").json["categories"]}

        # Neu dabei: natuerliche und nicht natuerliche Todesursache
        self.assertEqual("Natürliche Todesursache", kategorien()["natural-death"])
        self.assertEqual("Nicht natürliche Todesursache", kategorien()["unnatural-death"])

        felder = {"catalog_form": "1", "max_degree": "0",
                  "categories[0][id]": "lung", "categories[0][name]": "Atemwege",
                  "categories[1][id]": "kidney", "categories[1][name]": "Niere", "categories[1][delete]": "1",
                  "categories[2][id]": "other", "categories[2][name]": "Sonstiges", "categories[2][delete]": "1",
                  "categories[3][id]": "", "categories[3][name]": "Unfälle",
                  "entries[0][original]": "Markermutter", "entries[0][name]": "Markermutter", "entries[0][category]": "kidney"}
        self.assertIn(admin.formular("Admin", felder).status, (302, 303))
        neu = kategorien()
        self.assertEqual("Atemwege", neu["lung"])
        self.assertNotIn("kidney", neu)
        # "Sonstiges" laesst sich nicht loeschen; die neue bekommt eine eigene Kennung
        self.assertEqual(["lung", "other", "custom-1"], list(neu))
        self.assertEqual("Unfälle", neu["custom-1"])
        # Die Erkrankung der geloeschten Kategorie kommt zu "Sonstiges"
        self.assertEqual("other", self._kategorie("Markermutter"))
        self.assertIn('value="Unfälle"', admin.get("Admin").text)

    def _kategorie(self, krankheit):
        for e in U.sitzung("mitglied").get("Illnesses", "testbaum").json["illnesses"]:
            if e["illness"] == krankheit:
                return e["category"]

    def test_todesursache(self):
        # Zaehlt als Erkrankung am Todestag (Theodor *1.3.1900, +5.5.1970: 70), ohne Kategorie "Sonstiges"
        vater = next(e for e in U.sitzung("mitglied").get("FamilyHistory", "testbaum").json["illnesses"]
                     if e["illness"] == "Markertodesursache")
        self.assertEqual({"xref": "I1", "category": "other", "date": "5 MAY 1970", "age": 70},
                         {k: vater[k] for k in ("xref", "category", "date", "age")})
        # Schon als Erkrankung erfasst (auch anders geschrieben): nur einmal
        namen = [e["illness"] for e in U.sitzung("verwalter").get("Illnesses", "testbaum").json["illnesses"]]
        self.assertEqual(1, namen.count("Markerfremd"))
        self.assertNotIn("markerfremd", namen)

    def test_katalog_nur_fuer_mitglieder(self):
        self.assertNotEqual(200, U.sitzung().get("Catalog", "testbaum").status)

    def test_eintragen(self):
        # Bearbeiterin Anna traegt bei ihrer Mutter eine neue Erkrankung ein: ausstehende Aenderung, noch nicht sichtbar
        anna = U.sitzung("bearbeiter")
        self.assertIn('name="illness"', anna.get("List", "testbaum").text)
        a = anna.formular("Add", {"xref": "I2", "illness": "Markerneu", "category": "cancer", "date": "ABT 1970"}, "testbaum")
        self.assertIn(a.status, (302, 303))
        neu = umgebung.sql("SELECT new_gedcom FROM wt_change WHERE xref='I2' AND status='pending'")
        self.assertEqual(1, len(neu))
        self.assertIn("1 FACT Markerneu\n2 TYPE Illness\n2 DATE ABT 1970\n2 RESN confidential", neu[0][0])
        self.assertNotIn("Markerneu", U.sitzung("mitglied").get("Illnesses", "testbaum").text)
        # neuer Name kam mit seiner Kategorie in den Katalog
        katalog = {e["name"]: e["category"] for e in U.sitzung("mitglied").get("Catalog", "testbaum").json["illnesses"]}
        self.assertEqual("cancer", katalog["Markerneu"])

        # Admin (Aenderungen sofort angenommen) traegt per JSON bei Fritz ein; Fritz sieht es, der Admin selbst nicht
        admin = U.sitzung("admin")
        self.assertEqual({"ok": True}, admin.json_post("Illness", "testbaum", {"xref": "I12", "illness": "Markeradmin@x"}).json)
        self.assertIn("Markeradmin@x", U.sitzung("verwalter").get("Illnesses", "testbaum").text)
        self.assertNotIn("Markeradmin", admin.get("Illnesses", "testbaum").text)
        self.assertIn("1 FACT Markeradmin@@x\n2 TYPE Illness\n2 RESN confidential",
                      umgebung.sql("SELECT i_gedcom FROM wt_individuals WHERE i_id='I12'")[0][0])
        # webtrees zeigt den Typ uebersetzt (Verwalter sieht vertrauliche Fakten)
        seite = personenseite(U.sitzung("verwalter"), "I12")
        self.assertEqual(200, seite.status)
        self.assertIn("Erkrankung", seite.text)
        self.assertNotIn(">Illness<", seite.text)

    def test_erkrankungen_einer_person(self):
        # Dieselbe Regel wie in der Liste, je Person; Todesursachen stehen beim Tod, nicht hier.
        fakten = {"I2": "Markermutter", "I8": "Markerschwager", "I9": "Markernichte", "I10": "Markerpartnervater",
                  "I12": "Markerfremd", "I13": "Markeradoptiert"}
        for konto, sichtbar in SICHTBAR.items():
            s = U.sitzung(konto)
            for xref, marker in fakten.items():
                antwort = s.get("PersonIllnesses", "testbaum", xref=xref)
                self.assertEqual(200, antwort.status, (konto, xref))
                namen = [e["illness"] for e in antwort.json["illnesses"] if not e["isPending"]]
                # test_eintragen kann bei Fritz eine weitere angenommen haben
                if marker in sichtbar:
                    self.assertIn(marker, namen, (konto, xref))
                else:
                    self.assertEqual([], namen, (konto, xref))
        self.assertEqual([], U.sitzung("mitglied").get("PersonIllnesses", "testbaum", xref="I1").json["illnesses"])
        mutter = U.sitzung("mitglied").get("PersonIllnesses", "testbaum", xref="I2").json
        self.assertFalse(mutter["canEdit"])
        self.assertTrue(mutter["illnesses"][0]["id"])
        self.assertTrue(U.sitzung("bearbeiter").get("PersonIllnesses", "testbaum", xref="I2").json["canEdit"])
        self.assertNotEqual(200, U.sitzung().get("PersonIllnesses", "testbaum", xref="I2").status)

    def test_erkrankung_aendern_und_loeschen(self):
        anna = U.sitzung("bearbeiter")

        def mutter():
            return next(e for e in anna.get("PersonIllnesses", "testbaum", xref="I2").json["illnesses"]
                        if e["illness"].startswith("Markermutter"))

        def neuestes():
            return umgebung.sql("SELECT new_gedcom FROM wt_change WHERE xref='I2' AND status='pending' ORDER BY change_id DESC")[0][0]

        vorher = umgebung.sql("SELECT COALESCE(MAX(change_id), 0) FROM wt_change")[0][0]
        # Die Aenderungen dieses Tests verwerfen - die anderen Tests erwarten die Mutter unveraendert.
        self.addCleanup(umgebung.sql, "DELETE FROM wt_change WHERE change_id > ?", vorher)
        alt = mutter()["id"]
        rumpf = {"xref": "I2", "id": alt, "illness": "Markermutter2", "date": "ABT 1980"}
        # Nur Bearbeiter, und nur bei Personen, deren Erkrankungen sie sehen
        self.assertEqual(400, U.sitzung("mitglied").json_post("IllnessUpdate", "testbaum", rumpf).status)
        self.assertEqual(400, U.sitzung("admin").json_post("IllnessUpdate", "testbaum", rumpf).status)
        self.assertEqual(400, anna.json_post("IllnessUpdate", "testbaum", {**rumpf, "id": "nicht-da"}).status)
        self.assertEqual(400, anna.json_post("IllnessUpdate", "testbaum", {**rumpf, "date": "kein Datum"}).status)

        self.assertEqual({"ok": True}, anna.json_post("IllnessUpdate", "testbaum", rumpf).json)
        # TYPE bleibt, wie er war ("Erkrankung" in testbaum.ged)
        self.assertIn("1 FACT Markermutter2\n2 TYPE Erkrankung\n2 DATE ABT 1980\n2 RESN confidential", neuestes())
        # bis zur Freigabe zeigt die Liste noch die alte
        self.assertIn("Markermutter", U.sitzung("mitglied").get("Illnesses", "testbaum").text)
        self.assertNotIn("Markermutter2", U.sitzung("mitglied").get("Illnesses", "testbaum").text)

        neu = mutter()
        self.assertEqual(("Markermutter2", "ABT 1980", True), (neu["illness"], neu["date"], neu["isPending"]))
        self.assertEqual(400, U.sitzung("mitglied").json_post("IllnessDelete", "testbaum", {"xref": "I2", "id": neu["id"]}).status)
        self.assertEqual({"ok": True}, anna.json_post("IllnessDelete", "testbaum", {"xref": "I2", "id": neu["id"]}).json)
        self.assertNotIn("Markermutter", neuestes())

    def test_teilnahme(self):
        paul, anna, fritz = U.sitzung("mitglied"), U.sitzung("bearbeiter"), U.sitzung("verwalter")

        def setzen(sitzung, xref, nein):
            return sitzung.json_post("Participation", "testbaum", {"xref": xref, "isOptedOut": nein})

        self.addCleanup(setzen, fritz, "I2", False)
        self.addCleanup(setzen, fritz, "I3", False)

        # Paul entscheidet fuer sich und sein Kind unter 18, nicht fuer seine Mutter
        eigen = paul.get("Participation", "testbaum").json
        self.assertEqual(["I3", "I6"], [s["xref"] for s in eigen["subjects"]])
        self.assertEqual((False, []), (eigen["canManage"], eigen["optedOut"]))
        self.assertEqual(400, setzen(paul, "I2", True).status)
        self.assertEqual(400, paul.json_post("Participation", "testbaum", {"xref": "I3"}).status)

        # Der Verwalter nimmt die Mutter heraus (z. B. auf ihre Bitte): fuer alle gesperrt, auch fuer ihn
        self.assertEqual({"ok": True}, setzen(fritz, "I2", True).json)
        self.assertEqual(["I2"], [s["xref"] for s in fritz.get("Participation", "testbaum").json["optedOut"]])
        for sitzung in (paul, anna):
            self.assertNotIn("Markermutter", sitzung.get("Illnesses", "testbaum").text)
            self.assertNotIn("Markermutter", sitzung.get("List", "testbaum").text)
            self.assertNotIn("Markermutter", sitzung.get("FamilyHistory", "testbaum").text)
            self.assertEqual([], sitzung.get("PersonIllnesses", "testbaum", xref="I2").json["illnesses"])
        a = anna.json_post("Illness", "testbaum", {"xref": "I2", "illness": "Markergesperrt"})
        self.assertEqual((400, False), (a.status, a.json["ok"]))
        # ...aber als gesperrt erkennbar - nur fuer die, die sie sonst saehen
        historie = paul.get("FamilyHistory", "testbaum").json
        self.assertEqual(["I2"], [e["xref"] for e in historie["optedOut"]])
        self.assertEqual((1, "Mutter"), (historie["optedOut"][0]["degree"], historie["optedOut"][0]["relationship"]))
        self.assertEqual(["I2"], [e["xref"] for e in paul.get("Illnesses", "testbaum").json["optedOut"]])
        self.assertTrue(paul.get("PersonIllnesses", "testbaum", xref="I2").json["isOptedOut"])
        self.assertIn("Nehmen nicht teil", paul.get("History", "testbaum").text)
        self.assertIn("Nehmen nicht teil", paul.get("List", "testbaum").text)
        self.assertFalse(fritz.get("PersonIllnesses", "testbaum", xref="I2").json["isOptedOut"])
        self.assertEqual([], fritz.get("Illnesses", "testbaum").json["optedOut"])
        self.assertNotIn("Nehmen nicht teil", fritz.get("List", "testbaum").text)
        # die Verwandten der Mutter sieht Paul weiter
        self.assertIn("Markernichte", paul.get("Illnesses", "testbaum").text)

        # Paul nimmt sich selbst heraus - per Formular - und wieder herein
        self.assertIn(paul.formular("ParticipationForm", {"xref": "I3", "opt_out": "1"}, "testbaum").status, (302, 303))
        self.assertTrue(paul.get("Participation", "testbaum").json["subjects"][0]["isOptedOut"])
        self.assertEqual({"ok": True}, setzen(paul, "I3", False).json)
        self.assertFalse(paul.get("Participation", "testbaum").json["subjects"][0]["isOptedOut"])

        # wieder dabei: die Mutter erscheint wieder
        self.assertEqual({"ok": True}, setzen(fritz, "I2", False).json)
        self.assertIn("Markermutter", paul.get("Illnesses", "testbaum").text)

    def test_erkrankung_im_menue_tatsache_hinzufuegen(self):
        anna = U.sitzung("bearbeiter")
        tag = "_FAMILY_HEALTH_ILLNESS"
        # Eintrag "Erkrankung" in der Liste "Tatsache hinzufuegen" der Personenseite
        self.assertIn(f'<option value="{tag}">Erkrankung</option>', personenseite(anna, "I8").text)
        # Er fuehrt zum Formular des Moduls fuer diese Person; andere Tatsachen weiter zu webtrees
        weiter = anna._senden(umgebung.urllib.request.Request(anna.url(f"/tree/testbaum/add-fact/I8/{tag}")))
        self.assertIn(weiter.status, (302, 303))
        self.assertIn("Record", weiter.umleitung)
        self.assertIn("xref=I8", weiter.umleitung)
        self.assertEqual(200, anna._senden(umgebung.urllib.request.Request(anna.url("/tree/testbaum/add-fact/I8/OCCU"))).status)
        formular = anna.get("Record", "testbaum", xref="I8")
        self.assertEqual(200, formular.status)
        self.assertIn('name="illness"', formular.text)
        self.assertIn('name="from" value="individual"', formular.text)
        # Nur fuer Bearbeiter
        self.assertNotEqual(200, U.sitzung("mitglied").get("Record", "testbaum", xref="I8").status)
        # Speichern: als FACT, zurueck zur Person; bei einem Fehler zurueck zum Formular
        a = anna.formular("Add", {"xref": "I8", "illness": "Markermenue", "from": "individual"}, "testbaum")
        self.assertIn(a.status, (302, 303))
        self.assertIn("individual%2FI8", a.umleitung)
        neu = umgebung.sql("SELECT new_gedcom FROM wt_change WHERE xref='I8' AND status='pending'")
        self.assertIn("1 FACT Markermenue\n2 TYPE Illness\n2 RESN confidential", neu[-1][0])
        self.assertNotIn(tag, neu[-1][0])
        fehler = anna.formular("Add", {"xref": "I8", "illness": "", "from": "individual"}, "testbaum")
        self.assertIn("Record", fehler.umleitung)

    def test_datumsfeld_von_webtrees(self):
        # Das Datum hat das Feld von webtrees: wandelt 12.3.1975 um, mit Kalender und Hilfe zum Format
        formular = U.sitzung("bearbeiter").get("Record", "testbaum", xref="I8").text
        self.assertIn("data-wt-reformat-date-order=", formular)
        self.assertIn('id="caldivdate"', formular)
        # Der Hilfe-Knopf braucht den Dialog von webtrees auf der Seite
        self.assertIn('id="wt-ajax-modal"', formular)
        self.assertIn('id="wt-ajax-modal"', U.sitzung("bearbeiter").get("List", "testbaum").text)

    def test_menue_icon(self):
        # Der Menuepunkt hat eine eigene Klasse und ein Icon in den Themes mit Icons
        seite = U.sitzung("mitglied").get("List", "testbaum").text
        self.assertIn("menu-list-family-health", seite)
        self.assertIn(".wt-theme-webtrees .menu-list-family-health:before{content:url(", seite)

    def test_eintragen_abgelehnt(self):
        mitglied = U.sitzung("mitglied")
        self.assertNotIn('name="illness"', mitglied.get("List", "testbaum").text)
        a = mitglied.json_post("Illness", "testbaum", {"xref": "I3", "illness": "Markerverboten"})
        self.assertEqual((400, False), (a.status, a.json["ok"]))
        admin = U.sitzung("admin")
        for rumpf in ({"xref": "I3", "illness": ""}, {"xref": "I3", "illness": "X", "date": "kein Datum"},
                      {"xref": "I999", "illness": "X"}, {"xref": "I3", "illness": "y" * 121}):
            self.assertEqual(400, admin.json_post("Illness", "testbaum", rumpf).status, rumpf)
        self.assertEqual(403, U.sitzung().json_post("Illness", "testbaum", {"xref": "I3", "illness": "X"}).status)
        self.assertNotIn("Markerverboten", umgebung.sql("SELECT group_concat(i_gedcom) FROM wt_individuals")[0][0])

    def test_anamnese(self):
        paul = U.sitzung("mitglied")
        # Eigene Anamnese: Mutter (1. Grad, "Mutter"), Nichte (2.); der Vater der Partnerin ist mit Paul nicht verwandt
        seite = paul.get("History", "testbaum").text
        self.assertIn("Familienanamnese von", seite)
        self.assertIn("Markermutter", seite)
        self.assertIn("Markernichte", seite)
        self.assertNotIn("Markerpartnervater", seite)
        self.assertIn("Mutter", seite)
        # Maria *2.4.1905, Diagnose ABT 1960: webtrees rechnet 54 - nicht frueh
        self.assertRegex(seite, r"<td>\s*54\s*</td>")
        self.assertNotIn("früh aufgetreten</span>", seite)
        # Auswahl: Paul und sein Kind unter 18, nicht das erwachsene, nicht das Adoptivkind
        self.assertIn("xref=I6", seite)
        self.assertNotIn("xref=I7", seite)
        self.assertNotIn("xref=I13", seite)

        # Anamnese des Kindes: Grossvater muetterlicherseits, Diagnose mit 35 -> frueh; Grossmutter 2. Grad
        kind = paul.get("History", "testbaum", xref="I6").text
        self.assertIn("Markerpartnervater", kind)
        self.assertIn("früh aufgetreten</span>", kind)
        self.assertIn("Markermutter", kind)
        for marker in ("Markerschwager", "Markerfremd", "Markeradoptiert"):
            self.assertNotIn(marker, kind)

        # Filter nach Kategorie: alle Marker sind "Sonstiges"
        self.assertIn("Markermutter", paul.get("History", "testbaum", xref="I6", category="other").text)
        self.assertNotIn("Markermutter", paul.get("History", "testbaum", xref="I6", category="cancer").text)

    def test_anamnese_json(self):
        paul = U.sitzung("mitglied")
        eigene = paul.get("FamilyHistory", "testbaum").json
        self.assertEqual(["I3", "I6"], [p["xref"] for p in eigene["subjects"]])
        self.assertEqual(("I3", 50), (eigene["xref"], eigene["earlyAge"]))
        mutter = next(e for e in eigene["illnesses"] if e["illness"] == "Markermutter")
        self.assertEqual({"xref": "I2", "relationship": "Mutter", "degree": 1, "category": "other", "date": "ABT 1960",
                          "dateText": "um 1960", "age": 54, "isEarly": False},
                         {k: mutter[k] for k in ("xref", "relationship", "degree", "category", "date", "dateText", "age", "isEarly")})
        kind = paul.get("FamilyHistory", "testbaum", xref="I6").json
        ernst = next(e for e in kind["illnesses"] if e["illness"] == "Markerpartnervater")
        self.assertEqual((2, 34, True), (ernst["degree"], ernst["age"], ernst["isEarly"]))
        self.assertEqual(404, paul.get("FamilyHistory", "testbaum", xref="I12").status)
        self.assertEqual({"subjects": [], "xref": None, "earlyAge": 50, "illnesses": [], "optedOut": []},
                         U.sitzung("admin").get("FamilyHistory", "testbaum").json)

    def test_anamnese_nur_eigene_linie(self):
        # Fremde Person, erwachsenes Kind, Mutter: keine Anamnese - und kein Marker in der Antwort
        paul = U.sitzung("mitglied")
        for xref in ("I12", "I7", "I2", "I999"):
            a = paul.get("History", "testbaum", xref=xref)
            self.assertEqual(404, a.status, xref)
            for marker in MARKER:
                self.assertNotIn(marker, a.text)
        self.assertNotEqual(200, U.sitzung().get("History", "testbaum").status)
        self.assertIn("keiner Person", U.sitzung("admin").get("History", "testbaum").text)

    def test_frueh_einstellbar(self):
        admin = U.sitzung("admin")
        try:
            admin.formular("Admin", {"max_degree": "0", "early_age": "60"})
            self.assertIn('value="60"', admin.get("Admin").text)
            self.assertIn("früh aufgetreten</span>", U.sitzung("mitglied").get("History", "testbaum").text)
            admin.formular("Admin", {"max_degree": "0", "early_age": "0"})
            self.assertNotIn("früh aufgetreten</span>", U.sitzung("mitglied").get("History", "testbaum", xref="I6").text)
        finally:
            admin.formular("Admin", {"max_degree": "0", "early_age": "50"})

    def test_ohne_person_ein_hinweis(self):
        self.assertIn("keiner Person", U.sitzung("admin").get("List", "testbaum").text)

    def test_seite_nur_fuer_mitglieder(self):
        gast = U.sitzung().get("List", "testbaum")
        self.assertNotEqual(200, gast.status, gast)
        mitglied = U.sitzung("mitglied").get("List", "testbaum")
        self.assertEqual(200, mitglied.status, mitglied)
        self.assertIn("Familiengesundheit", mitglied.text)

    def test_einstellungen(self):
        s = U.sitzung("admin")
        self.assertIn('name="max_degree"', s.get("Admin").text)
        self.assertIn(s.formular("Admin", {"max_degree": "3"}).status, (302, 303))
        self.assertIn('value="3" selected', s.get("Admin").text)
        s.formular("Admin", {"max_degree": "99"})
        self.assertIn('value="0" selected', s.get("Admin").text)

    def test_ohne_admin_keine_einstellungen(self):
        self.assertNotEqual(200, U.sitzung("verwalter").get("Admin").status)


if __name__ == "__main__":
    sys.path.insert(0, umgebung.HIER)
    unittest.main(verbosity=2)
