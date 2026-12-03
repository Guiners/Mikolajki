import contextlib
import io
import json
from pathlib import Path
import smtplib
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import main
import odtworz_losowanie


class LosowanieTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.state_patch = patch.object(main, "STATE_FILE", self.folder / "postep_wysylki.json")
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.test_state_patch = patch.object(main, "TEST_STATE_FILE", self.folder / "postep_testu_grupowego.json")
        self.test_state_patch.start()
        self.addCleanup(self.test_state_patch.stop)
        self.uczestnicy = {f"Osoba{i}": f"osoba{i}@example.com" for i in range(10)}
        self.nadawca = "test@wp.pl"

    def nowy_stan(self):
        return main.utworz_stan(self.uczestnicy, main.losuj(self.uczestnicy), self.nadawca)

    def odczytaj(self):
        return json.loads(main.STATE_FILE.read_text(encoding="utf-8"))

    def run_production(self, klient, odpowiedzi=("TAK",)):
        with patch("builtins.input", side_effect=odpowiedzi), \
                patch.object(main, "wczytaj_env", return_value=(self.nadawca, "haslo")), \
                patch.object(main.smtplib, "SMTP_SSL", return_value=klient), \
                contextlib.redirect_stdout(io.StringIO()) as wyjscie:
            wynik = main.wyslij(self.uczestnicy)
        return wynik, wyjscie.getvalue()

    def test_kazdy_daje_i_otrzymuje_jeden_prezent(self):
        for liczba in range(2, 31):
            osoby = {f"N{i}": f"n{i}@example.com" for i in range(liczba)}
            for _ in range(30):
                pary = main.losuj(osoby)
                self.assertEqual(set(pary), set(osoby))
                self.assertEqual(sorted(pary.values()), sorted(osoby))
                self.assertTrue(all(a != b for a, b in pary.items()))

    def test_para_wzajemna_dozwolona(self):
        self.assertEqual(main.losuj({"A": "a@example.com", "B": "b@example.com"}), {"A": "B", "B": "A"})

    def test_niepoprawni_uczestnicy(self):
        for osoby in ({}, {"A": "a@example.com"}, {"A": "x@example.com", "B": "x@example.com"}):
            with self.assertRaises(ValueError):
                main.losuj(osoby)

    def test_json_nie_pomija_powtorzonego_nicku(self):
        plik = self.folder / "losowanie.json"
        plik.write_text('{"A":"a@example.com","A":"b@example.com","B":"c@example.com"}', encoding="utf-8")
        with patch.object(main, "PARTICIPANTS_FILE", plik), self.assertRaisesRegex(ValueError, "powtarza"):
            main.wczytaj_uczestnikow()

    def test_tryb_1_pokazuje_listy_i_maile_z_tego_samego_losowania_bez_wysylki(self):
        plik = self.folder / "losowanie.json"
        plik.write_text(json.dumps(self.uczestnicy), encoding="utf-8")
        pary = main.losuj(self.uczestnicy)
        with patch("builtins.input", side_effect=["1", "1"]), \
                patch.object(main, "PARTICIPANTS_FILE", plik), \
                patch.object(main, "losuj", return_value=pary) as losuj, \
                patch.object(main, "wczytaj_env") as env, \
                patch.object(main, "wczytaj_stan") as stan, \
                patch.object(main, "zapisz_stan") as zapis, \
                patch.object(main.smtplib, "SMTP_SSL") as smtp, \
                contextlib.redirect_stdout(io.StringIO()) as wyjscie:
            self.assertEqual(main.main(), 0)
            losuj.assert_called_once_with(self.uczestnicy)
            env.assert_not_called()
            stan.assert_not_called()
            zapis.assert_not_called()
            smtp.assert_not_called()
        tekst = wyjscie.getvalue()
        for nick, odbiorca in pary.items():
            email = self.uczestnicy[nick]
            self.assertIn(f"{nick} → {odbiorca}", tekst)
            self.assertIn(f"{email} → {odbiorca}", tekst)
            mail = main.utworz_wiadomosc(email, odbiorca)
            self.assertIn(f"Do: {email}\nTemat: {mail['Subject']}\n\n{mail.get_content()}", tekst)
        self.assertLess(tekst.index("--- KTO KOMU"), tekst.index("--- ADRESY I WYNIKI"))
        self.assertLess(tekst.index("--- ADRESY I WYNIKI"), tekst.index("--- PEŁNE WIADOMOŚCI"))
        self.assertFalse(main.STATE_FILE.exists())

    def test_jedna_zgoda_jedno_logowanie_zapis_i_brak_ujawniania(self):
        klient = MagicMock()
        wynik, tekst = self.run_production(klient)
        self.assertEqual(wynik, 0)
        klient.login.assert_called_once_with(self.nadawca, "haslo")
        self.assertEqual(klient.send_message.call_count, 10)
        stan = self.odczytaj()
        self.assertTrue(all(p["status"] == "wyslano" for p in stan["kolejka"]))
        self.assertNotIn("haslo", main.STATE_FILE.read_text(encoding="utf-8"))
        for pozycja, wysylka in zip(stan["kolejka"], klient.send_message.call_args_list):
            mail = wysylka.args[0]
            nick = pozycja["nick"]
            self.assertEqual(mail["To"], self.uczestnicy[nick])
            self.assertIn(f"Wylosowałeś użytkownika: {pozycja['wylosowany']}.", mail.get_content())
            self.assertNotIn(nick, tekst)
            self.assertNotIn(self.uczestnicy[nick], tekst)
            self.assertIsNone(mail["Cc"])
            self.assertIsNone(mail["Bcc"])

    def test_restart_po_9_mailach_wznawia_tylko_dziesiaty_bez_losowania(self):
        klient = MagicMock()
        klient.send_message.side_effect = [None] * 9 + [smtplib.SMTPDataError(451, b"try later")]
        self.assertEqual(self.run_production(klient, ("TAK", "ZAKONCZ"))[0], 1)
        zapis = self.odczytaj()
        self.assertEqual([p["status"] for p in zapis["kolejka"]], ["wyslano"] * 9 + ["oczekuje"])
        drugi = MagicMock()
        with patch.object(main, "losuj", side_effect=AssertionError("Nie wolno losować ponownie")):
            self.assertEqual(self.run_production(drugi)[0], 0)
        drugi.send_message.assert_called_once()
        mail = drugi.send_message.call_args.args[0]
        self.assertEqual(mail["Message-ID"], zapis["kolejka"][9]["message_id"])
        self.assertEqual(mail.get_content(), zapis["kolejka"][9]["tresc"])
        self.assertEqual(self.odczytaj()["kolejka"][:9], zapis["kolejka"][:9])

    def test_ponowienie_w_tym_samym_uruchomieniu(self):
        stan = self.nowy_stan()
        main.zapisz_stan(stan)
        pierwszy, drugi = MagicMock(), MagicMock()
        pierwszy.send_message.side_effect = [None] * 9 + [smtplib.SMTPDataError(451, b"temporary")]
        with patch.object(main.smtplib, "SMTP_SSL", side_effect=[pierwszy, drugi]), \
                patch("builtins.input", return_value="PONOW"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.wyslij_kolejke(stan, self.nadawca, "haslo"), 0)
        drugi.send_message.assert_called_once()
        self.assertEqual(pierwszy.send_message.call_args.args[0].as_string(), drugi.send_message.call_args.args[0].as_string())

    def test_wszystko_wyslane_nie_laczy_nie_pyta_nie_losuje(self):
        self.run_production(MagicMock())
        with patch.object(main.smtplib, "SMTP_SSL") as smtp, patch("builtins.input") as pytanie, \
                patch.object(main, "losuj") as losuj, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.wyslij(self.uczestnicy), 0)
            smtp.assert_not_called()
            pytanie.assert_not_called()
            losuj.assert_not_called()

    def test_odmowa_logowania_nie_traci_losowania(self):
        klient = MagicMock()
        klient.login.side_effect = smtplib.SMTPAuthenticationError(535, b"auth failed")
        self.assertEqual(self.run_production(klient, ("TAK", "ZAKONCZ"))[0], 1)
        zapis = self.odczytaj()
        self.assertTrue(all(p["status"] == "oczekuje" for p in zapis["kolejka"]))
        klient.send_message.assert_not_called()
        drugi = MagicMock()
        self.run_production(drugi)
        self.assertEqual(drugi.send_message.call_count, 10)
        self.assertEqual([p["wylosowany"] for p in self.odczytaj()["kolejka"]], [p["wylosowany"] for p in zapis["kolejka"]])

    def test_niepewny_status_po_restart_nie_wysyla_bez_decyzji(self):
        klient = MagicMock()
        klient.send_message.side_effect = smtplib.SMTPServerDisconnected("timeout")
        self.assertEqual(self.run_production(klient, ("TAK", "ZAKONCZ"))[0], 1)
        self.assertEqual(self.odczytaj()["kolejka"][0]["status"], "w_trakcie")
        drugi = MagicMock()
        self.assertEqual(self.run_production(drugi, ("TAK", "ZAKONCZ"))[0], 1)
        drugi.login.assert_not_called()
        drugi.send_message.assert_not_called()

    def test_niepewny_status_mozna_oznaczyc_jako_wyslany(self):
        stan = self.nowy_stan()
        stan["kolejka"][0]["status"] = "w_trakcie"
        main.zapisz_stan(stan)
        klient = MagicMock()
        self.assertEqual(self.run_production(klient, ("TAK", "WYSLANO"))[0], 0)
        self.assertEqual(klient.send_message.call_count, 9)
        self.assertTrue(all(p["status"] == "wyslano" for p in self.odczytaj()["kolejka"]))

    def test_awaria_przed_send_zapisuje_niepewny_status(self):
        klient = MagicMock()
        klient.send_message.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_production(klient)
        self.assertEqual(self.odczytaj()["kolejka"][0]["status"], "w_trakcie")

    def test_brak_zapisu_blokuje_pierwsza_wysylke(self):
        klient = MagicMock()
        with patch.object(main.os, "replace", side_effect=OSError("disk full")), self.assertRaises(main.BladZapisu):
            self.run_production(klient)
        klient.login.assert_not_called()
        klient.send_message.assert_not_called()

    def test_awaria_zapisu_po_przyjeciu_maila_zatrzymuje_kolejke(self):
        klient = MagicMock()
        original = main.zapisz_stan
        def zapis(stan):
            if any(p["status"] == "wyslano" for p in stan["kolejka"]):
                raise main.BladZapisu("disk full")
            original(stan)
        with patch.object(main, "zapisz_stan", side_effect=zapis), self.assertRaises(main.BladZapisu):
            self.run_production(klient)
        klient.send_message.assert_called_once()
        self.assertEqual(self.odczytaj()["kolejka"][0]["status"], "w_trakcie")

    def test_zmiana_uczestnikow_i_uszkodzony_plik_blokuja_wysylke(self):
        main.zapisz_stan(self.nowy_stan())
        with self.assertRaises(ValueError):
            main.wczytaj_stan({"A": "a@example.com", "B": "b@example.com"})
        main.STATE_FILE.write_text('{broken', encoding="utf-8")
        with patch.object(main, "losuj") as losuj, self.assertRaises(ValueError):
            main.wyslij(self.uczestnicy)
        losuj.assert_not_called()

    def test_blokada_starej_niezapisanej_akcji(self):
        main.zapisz_stan({"wersja": 1, "status": "wymaga_odtworzenia"})
        with patch.object(main, "losuj") as losuj, patch.object(main.smtplib, "SMTP_SSL") as smtp, \
                self.assertRaisesRegex(ValueError, "odtworzyć"):
            main.wyslij(self.uczestnicy)
        losuj.assert_not_called()
        smtp.assert_not_called()

    def test_nowe_losowanie_po_awarii_wymaga_zgody_i_wysyla_wszystkim(self):
        marker = {"wersja": 1, "status": "wymaga_odtworzenia", "uczestnicy": self.uczestnicy,
                  "potwierdzonych_wysylek": 9}
        main.zapisz_stan(marker)
        poprzedni = main.STATE_FILE.read_bytes()
        anulowany = MagicMock()
        with patch.object(main, "losuj") as losuj:
            self.assertEqual(self.run_production(anulowany, ("",))[0], 0)
            losuj.assert_not_called()
        anulowany.login.assert_not_called()
        self.assertEqual(main.STATE_FILE.read_bytes(), poprzedni)
        klient = MagicMock()
        wynik, tekst = self.run_production(klient)
        self.assertEqual(wynik, 0)
        self.assertIn("NOWE LOSOWANIE dla wszystkich", tekst)
        klient.login.assert_called_once()
        self.assertEqual(klient.send_message.call_count, 10)
        for call in klient.send_message.call_args_list:
            mail = call.args[0]
            self.assertIn("NOWE LOSOWANIE", mail["Subject"])
            self.assertIn("NOWE LOSOWANIE", mail.get_content())
            self.assertIn("poprzedni wynik jest nieaktualny", mail.get_content())
        self.assertTrue(all(p["status"] == "wyslano" for p in self.odczytaj()["kolejka"]))

    def test_rownolegle_uruchomienie_zablokowane(self):
        with main.blokada_wysylki():
            with self.assertRaises(ValueError):
                with main.blokada_wysylki():
                    self.fail("Uzyskano dwie blokady")
        with main.blokada_wysylki():
            pass

    def test_brak_zgody_nie_laczy_z_poczta(self):
        klient = MagicMock()
        self.assertEqual(self.run_production(klient, ("nie",))[0], 0)
        klient.login.assert_not_called()
        self.assertFalse(main.STATE_FILE.exists())

    def test_test_maila_jeden_odbiorca_bez_losowania_i_postepu(self):
        klient = MagicMock()
        with patch("builtins.input", side_effect=["1", "2", "TAK"]), \
                patch.object(main, "wczytaj_env", return_value=(self.nadawca, "haslo")), \
                patch.object(main, "wczytaj_uczestnikow") as osoby, \
                patch.object(main.smtplib, "SMTP_SSL", return_value=klient), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.main(), 0)
        osoby.assert_not_called()
        klient.send_message.assert_called_once()
        mail = klient.send_message.call_args.args[0]
        self.assertEqual(mail["To"], "robert.kozak26@gmail.com")
        self.assertEqual(mail.get_content(), "test\n")
        self.assertFalse(main.STATE_FILE.exists())

    def run_group_test(self, klient, odpowiedzi=("1", "3", "TAK")):
        with patch("builtins.input", side_effect=odpowiedzi), \
                patch.object(main, "wczytaj_env", return_value=(self.nadawca, "haslo")), \
                patch.object(main, "wczytaj_uczestnikow", return_value=self.uczestnicy), \
                patch.object(main, "losuj", side_effect=AssertionError("Test nie losuje par")), \
                patch.object(main.smtplib, "SMTP_SSL", return_value=klient), \
                contextlib.redirect_stdout(io.StringIO()):
            return main.main()

    def test_grupowy_wszyscy_dokladna_tresc_jedna_sesja_bez_zmiany_produkcji(self):
        main.zapisz_stan({"wersja": 1, "status": "wymaga_odtworzenia"})
        poprzedni = main.STATE_FILE.read_bytes()
        klient = MagicMock()
        self.assertEqual(self.run_group_test(klient), 0)
        klient.login.assert_called_once_with(self.nadawca, "haslo")
        self.assertEqual(klient.send_message.call_count, len(self.uczestnicy))
        for adres, call in zip(self.uczestnicy.values(), klient.send_message.call_args_list):
            mail = call.args[0]
            self.assertEqual(mail["To"], adres)
            self.assertEqual(mail["Subject"], "TEST KURWA TEST")
            self.assertEqual(mail.get_content(), "DZIURUJ DZIURUJ DZIURUJ DZIURUJ\n")
            self.assertIsNone(mail["Cc"])
            self.assertIsNone(mail["Bcc"])
        self.assertEqual(main.STATE_FILE.read_bytes(), poprzedni)

    def test_grupowy_odmowa_nie_laczy_i_nie_czyta_hasla(self):
        klient = MagicMock()
        with patch.object(main, "wczytaj_env") as env, patch("builtins.input", return_value="nie"), \
                patch.object(main.smtplib, "SMTP_SSL", return_value=klient), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.wyslij_test_do_wszystkich(self.uczestnicy), 0)
        env.assert_not_called()
        klient.login.assert_not_called()
        self.assertFalse(main.TEST_STATE_FILE.exists())

    def test_grupowy_po_bledzie_wznawia_tylko_brakujacy_mail(self):
        pierwszy = MagicMock()
        pierwszy.send_message.side_effect = [None] * 9 + [smtplib.SMTPDataError(451, b"try later")]
        self.assertEqual(self.run_group_test(pierwszy, ("1", "3", "TAK", "ZAKONCZ")), 1)
        stan = json.loads(main.TEST_STATE_FILE.read_text(encoding="utf-8"))
        self.assertEqual([p["status"] for p in stan["kolejka"]], ["wyslano"] * 9 + ["oczekuje"])
        drugi = MagicMock()
        # Edycja stałych nie może blokować wznowienia ani zmieniać treści w trakcie akcji.
        with patch.object(main, "TEST_SUBJECT", "Zmieniony temat"), \
                patch.object(main, "TEST_BODY", "Zmieniona treść"):
            self.assertEqual(self.run_group_test(drugi), 0)
        drugi.send_message.assert_called_once()
        self.assertEqual(drugi.send_message.call_args.args[0]["Message-ID"], stan["kolejka"][-1]["message_id"])
        self.assertEqual(drugi.send_message.call_args.args[0]["Subject"], stan["kolejka"][-1]["temat"])
        self.assertEqual(drugi.send_message.call_args.args[0].get_content(), stan["kolejka"][-1]["tresc"])
        self.assertFalse(main.STATE_FILE.exists())

    def test_grupowy_zakonczony_test_mozna_powtorzyc_po_potwierdzeniu(self):
        pierwszy, drugi = MagicMock(), MagicMock()
        self.assertEqual(self.run_group_test(pierwszy), 0)
        self.assertEqual(self.run_group_test(drugi), 0)
        self.assertEqual(drugi.send_message.call_count, 10)
        self.assertNotEqual(pierwszy.send_message.call_args.args[0]["Message-ID"],
                            drugi.send_message.call_args.args[0]["Message-ID"])

    def test_podglad_i_produkcja_maja_taka_sama_tresc(self):
        pary = main.losuj(self.uczestnicy)
        with contextlib.redirect_stdout(io.StringIO()) as wyjscie:
            main.pokaz_wiadomosci(self.uczestnicy, pary)
        stan = main.utworz_stan(self.uczestnicy, pary, self.nadawca)
        for p in stan["kolejka"]:
            mail = main.odtworz_wiadomosc(stan, p)
            self.assertIn(f"Do: {mail['To']}\nTemat: {mail['Subject']}\n\n{mail.get_content()}", wyjscie.getvalue())

    def test_blad_logowania_ukrywa_haslo(self):
        klient = MagicMock()
        klient.login.side_effect = smtplib.SMTPAuthenticationError(535, b"auth test@wp.pl haslo aGFzbG8=")
        wynik, tekst = self.run_production(klient, ("TAK", "ZAKONCZ"))
        self.assertEqual(wynik, 1)
        self.assertIn("SMTP 535", tekst)
        for sekret in ("haslo", "test@wp.pl", "aGFzbG8="):
            self.assertNotIn(sekret, tekst)

    def test_odmowa_smtp_pokazuje_kod_i_typ_bez_danych_prywatnych(self):
        odpowiedz = b"temporary limit test@wp.pl osoba9@example.com Osoba9 haslo aGFzbG8="
        for blad in (smtplib.SMTPDataError(451, odpowiedz),
                     smtplib.SMTPSenderRefused(451, odpowiedz, self.nadawca),
                     smtplib.SMTPRecipientsRefused({"osoba9@example.com": (451, odpowiedz)})):
            with self.subTest(typ=type(blad).__name__):
                main.STATE_FILE.unlink(missing_ok=True)
                klient = MagicMock()
                klient.send_message.side_effect = [None] * 9 + [blad]
                wynik, tekst = self.run_production(klient, ("TAK", "ZAKONCZ"))
                self.assertEqual(wynik, 1)
                self.assertIn(type(blad).__name__, tekst)
                self.assertIn("SMTP 451", tekst)
                self.assertIn("temporary limit", tekst)
                self.assertIn("Połączenie SMTP #1", tekst)
                klient.login.assert_called_once()
                for sekret in (self.nadawca, "osoba9@example.com", "Osoba9", "haslo", "aGFzbG8="):
                    self.assertNotIn(sekret, tekst)
                self.assertEqual([p["status"] for p in self.odczytaj()["kolejka"]],
                                 ["wyslano"] * 9 + ["oczekuje"])

    def test_blad_zamykania_nie_powtarza_wysylki(self):
        klient = MagicMock()
        klient.close.side_effect = OSError("closed")
        self.assertEqual(self.run_production(klient)[0], 0)
        self.assertEqual(klient.send_message.call_count, 10)

    def test_env_zachowuje_haslo(self):
        plik = self.folder / ".env"
        plik.write_text('SMTP_EMAIL=test@wp.pl\nSMTP_PASSWORD="moje haslo!"\n', encoding="utf-8")
        with patch.object(main, "ENV_FILE", plik):
            self.assertEqual(main.wczytaj_env(), ("test@wp.pl", "moje haslo!"))

    def test_odtworzenie_wyznacza_tylko_brakujacy_przydzial(self):
        pary = main.losuj(self.uczestnicy)
        dziewiec = dict(list(pary.items())[:9])
        marker = {"status": "wymaga_odtworzenia", "uczestnicy": self.uczestnicy, "potwierdzonych_wysylek": 9}
        stan = odtworz_losowanie.odtworz(self.uczestnicy, marker, dziewiec, self.nadawca)
        self.assertEqual({p["nick"]: p["wylosowany"] for p in stan["kolejka"]}, pary)
        self.assertEqual([p["status"] for p in stan["kolejka"]], ["wyslano"] * 9 + ["oczekuje"])
        main.zapisz_stan(stan)
        klient = MagicMock()
        self.assertEqual(self.run_production(klient)[0], 0)
        klient.send_message.assert_called_once()

    def test_puste_przydzialy_nie_sa_zgadywane(self):
        marker = {"status": "wymaga_odtworzenia", "uczestnicy": self.uczestnicy, "potwierdzonych_wysylek": 9}
        with self.assertRaises(ValueError):
            odtworz_losowanie.odtworz(self.uczestnicy, marker, dict.fromkeys(list(self.uczestnicy)[:9], ""), self.nadawca)


if __name__ == "__main__":
    unittest.main()
