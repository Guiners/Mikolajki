"""Mikołajkowe losowanie: uruchom python main.py i wybierz tryb."""

import base64
from contextlib import contextmanager, suppress
import json
import msvcrt
import os
import re
from pathlib import Path
import secrets
import smtplib
import ssl
import tempfile
from email.message import EmailMessage
from email.utils import make_msgid

from constants import (
    EMAIL_BODY_TEMPLATE, EMAIL_SUBJECT, ENV_FILE, MIN_GIFT_RP,
    PARTICIPANTS_FILE, SINGLE_TEST_BODY, SINGLE_TEST_RECIPIENT, SINGLE_TEST_SUBJECT,
    SMTP_DOMAIN, SMTP_HOST, SMTP_PORT, SMTP_TIMEOUT, STATE_FILE,
    TEST_BODY, TEST_STATE_FILE, TEST_SUBJECT,
)


class BladZapisu(RuntimeError):
    pass


@contextmanager
def blokada_wysylki(plik_stanu=None):
    with (plik_stanu or STATE_FILE).with_suffix(".lock").open("a+b") as plik:
        if plik.tell() == 0:
            plik.write(b"0")
            plik.flush()
        plik.seek(0)
        try:
            msvcrt.locking(plik.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("Inna kopia programu obsługuje tę wysyłkę. Zamknij ją przed kontynuacją.") from None
        try:
            yield
        finally:
            plik.seek(0)
            msvcrt.locking(plik.fileno(), msvcrt.LK_UNLCK, 1)


def zapisz_stan(stan, plik_stanu=None):
    plik_stanu = plik_stanu or STATE_FILE
    tymczasowy = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=plik_stanu.parent,
                                         prefix=".postep-", suffix=".tmp", delete=False) as plik:
            tymczasowy = Path(plik.name)
            json.dump(stan, plik, ensure_ascii=False, indent=2)
            plik.flush()
            os.fsync(plik.fileno())
        os.replace(tymczasowy, plik_stanu)
    except OSError:
        raise BladZapisu(
            "Nie udało się zapisać postępu. Zatrzymano wysyłkę. "
            f"Zachowaj {plik_stanu.name} do wznowienia wysyłki."
        ) from None
    finally:
        if tymczasowy is not None:
            with suppress(OSError):
                tymczasowy.unlink(missing_ok=True)


def wczytaj_stan(uczestnicy, plik_stanu=None, test_grupowy=False, nowe_po_awarii=False):
    plik_stanu = plik_stanu or STATE_FILE
    if not plik_stanu.exists():
        return None
    try:
        stan = json.loads(plik_stanu.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeError):
        raise ValueError(f"Uszkodzony {plik_stanu.name}. Nie usuwaj zapisu wysyłki.") from None
    if not isinstance(stan, dict) or stan.get("wersja") != 1:
        raise ValueError(f"Nieprawidłowy format {plik_stanu.name}. Wysyłka zablokowana.")
    rodzaj = "test_grupowy" if test_grupowy else "losowanie"
    if stan.get("rodzaj", "losowanie") != rodzaj:
        raise ValueError("Zapis dotyczy innego trybu. Wysyłka zablokowana.")
    if stan.get("status") == "wymaga_odtworzenia":
        if nowe_po_awarii and not test_grupowy and stan.get("uczestnicy") == uczestnicy:
            return stan
        raise ValueError(
            "Poprzednia wysyłka zakończyła się po 9 z 10 maili bez zapisu przydziałów. "
            "Zablokowano nowe losowanie. Najpierw trzeba odtworzyć przydziały "
            "z wiadomości otrzymanych przez uczestników."
        )
    if stan.get("uczestnicy") != uczestnicy:
        raise ValueError("Lista uczestników różni się od zapisu. Przywróć poprzednią listę, aby wznowić wysyłkę.")
    kolejka = stan.get("kolejka")
    try:
        poprawny = (
            isinstance(stan["nadawca"], str)
            and isinstance(kolejka, list) and len(kolejka) == len(uczestnicy)
            and sorted(p["nick"] for p in kolejka) == sorted(uczestnicy)
            and all(p["status"] in ("oczekuje", "w_trakcie", "wyslano")
                    and all(isinstance(p[k], str) and p[k] for k in ("message_id", "temat", "tresc"))
                    for p in kolejka)
            and len({p["message_id"] for p in kolejka}) == len(kolejka)
        )
        if not test_grupowy:
            poprawny = (poprawny and sorted(p["wylosowany"] for p in kolejka) == sorted(uczestnicy)
                        and all(p["nick"] != p["wylosowany"] for p in kolejka))
    except (KeyError, TypeError):
        poprawny = False
    if not poprawny:
        raise ValueError("Nieprawidłowy zapis losowania lub postępu. Wysyłka zablokowana.")
    return stan


def utworz_stan(uczestnicy, pary, nadawca):
    kolejka = []
    for nick, odbiorca in pary.items():
        mail = utworz_wiadomosc(uczestnicy[nick], odbiorca, nadawca)
        kolejka.append({
            "nick": nick, "wylosowany": odbiorca, "status": "oczekuje",
            "message_id": make_msgid(domain=SMTP_DOMAIN),
            "temat": str(mail["Subject"]), "tresc": mail.get_content(),
        })
    return {"wersja": 1, "uczestnicy": uczestnicy.copy(), "nadawca": nadawca, "kolejka": kolejka}


def odtworz_wiadomosc(stan, pozycja):
    mail = EmailMessage()
    mail["From"] = stan["nadawca"]
    mail["To"] = stan["uczestnicy"][pozycja["nick"]]
    mail["Subject"] = pozycja["temat"]
    mail["Message-ID"] = pozycja["message_id"]
    mail.set_content(pozycja["tresc"])
    return mail


def slownik_bez_powtorzen(wpisy):
    wynik = {}
    for nick, email in wpisy:
        if nick in wynik:
            raise ValueError("W losowanie.json powtarza się nick. Każdy nick musi być unikalny.")
        wynik[nick] = email
    return wynik


def wczytaj_uczestnikow():
    if not PARTICIPANTS_FILE.exists():
        raise ValueError("Brakuje pliku losowanie.json ze słownikiem nicków i adresów e-mail.")
    try:
        uczestnicy = json.loads(
            PARTICIPANTS_FILE.read_text(encoding="utf-8-sig"), object_pairs_hook=slownik_bez_powtorzen
        )
    except json.JSONDecodeError:
        raise ValueError("Niepoprawny format JSON w pliku losowanie.json.") from None
    if not isinstance(uczestnicy, dict):
        raise ValueError("losowanie.json musi zawierać słownik nick: adres e-mail.")
    sprawdz_uczestnikow(uczestnicy)
    return uczestnicy


def sprawdz_uczestnikow(uczestnicy):
    if len(uczestnicy) < 2:
        raise ValueError("Dodaj przynajmniej dwie osoby w losowanie.json.")
    adresy = set()
    for nick, email in uczestnicy.items():
        if not isinstance(nick, str) or not nick.strip() or "\n" in nick or "\r" in nick:
            raise ValueError("Każdy nick musi być niepustym tekstem bez nowej linii.")
        if (not isinstance(email, str) or email.count("@") != 1
                or any(c.isspace() for c in email)
                or not all(email.split("@"))):
            raise ValueError("Popraw adresy e-mail w losowanie.json.")
        if email.casefold() in adresy:
            raise ValueError("Każda osoba musi mieć osobny adres e-mail.")
        adresy.add(email.casefold())


def losuj(uczestnicy):
    sprawdz_uczestnikow(uczestnicy)
    dawcy = list(uczestnicy)
    odbiorcy = dawcy.copy()
    generator = secrets.SystemRandom()
    while True:
        generator.shuffle(odbiorcy)
        if all(a != b for a, b in zip(dawcy, odbiorcy)):
            return dict(zip(dawcy, odbiorcy))


def wczytaj_env():
    if not ENV_FILE.exists():
        raise ValueError("Brakuje pliku .env obok main.py.")
    ustawienia = {}
    for linia in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        linia = linia.strip()
        if not linia or linia.startswith("#"):
            continue
        klucz, separator, wartosc = linia.partition("=")
        if not separator:
            raise ValueError("Niepoprawna linia w .env. Użyj NAZWA=wartość.")
        wartosc = wartosc.strip()
        if len(wartosc) >= 2 and wartosc[0] == wartosc[-1] and wartosc[0] in "\"'":
            wartosc = wartosc[1:-1]
        ustawienia[klucz.strip()] = wartosc
    email = ustawienia.get("SMTP_EMAIL", "").strip()
    haslo = ustawienia.get("SMTP_PASSWORD", "")
    if not email or not haslo:
        raise ValueError("Uzupełnij SMTP_EMAIL i SMTP_PASSWORD w pliku .env.")
    if email.count("@") != 1 or not email.lower().endswith(f"@{SMTP_DOMAIN}"):
        raise ValueError(f"W SMTP_EMAIL wpisz pełny adres nadawcy (@{SMTP_DOMAIN}).")
    return email, haslo


def potwierdz_wysylke(opis):
    print(f"\n{opis}")
    return input("Wpisz TAK, aby rozpocząć wysyłkę, lub naciśnij Enter, aby anulować: ").strip().lower() == "tak"


def bezpieczny_komunikat(tekst, nadawca, haslo, nicki=()):
    if isinstance(tekst, bytes):
        tekst = tekst.decode("utf-8", errors="replace")
    else:
        tekst = str(tekst)
    sekrety = [nadawca, haslo, f"\0{nadawca}\0{haslo}"]
    sekrety += [base64.b64encode(s.encode("utf-8")).decode("ascii") for s in sekrety]
    for sekret in sorted(sekrety, key=len, reverse=True):
        if sekret:
            tekst = tekst.replace(sekret, "[ukryto]")
    tekst = re.sub(r"[^\s<>]+@[^\s<>]+", "[adres ukryty]", tekst)
    for nick in sorted(nicki, key=len, reverse=True):
        tekst = re.sub(r"(?<!\w)" + re.escape(nick) + r"(?!\w)", "[nick ukryty]", tekst, flags=re.IGNORECASE)
    return "".join(c if c.isprintable() else " " for c in tekst)[:500]


def opis_bledu_smtp(blad, nadawca, haslo, nicki=()):
    def odpowiedz(kod, tekst):
        return f"SMTP {kod}: {bezpieczny_komunikat(tekst, nadawca, haslo, nicki)}"

    if isinstance(blad, smtplib.SMTPRecipientsRefused):
        # Klucze słownika zawierają adresy odbiorców — wyświetlamy tylko odpowiedzi.
        szczegoly = "; ".join(dict.fromkeys(odpowiedz(kod, tekst) for kod, tekst in blad.recipients.values()))
        return f"SMTPRecipientsRefused — odrzucono adres odbiorcy. {szczegoly}"
    if isinstance(blad, smtplib.SMTPResponseException):
        return f"{type(blad).__name__} — {odpowiedz(blad.smtp_code, blad.smtp_error)}"
    return f"{type(blad).__name__}: {bezpieczny_komunikat(blad, nadawca, haslo, nicki)}"


@contextmanager
def sesja_smtp(nadawca, haslo):
    smtp = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(), timeout=SMTP_TIMEOUT)
    try:
        try:
            smtp.login(nadawca, haslo)
        except smtplib.SMTPAuthenticationError as blad:
            odpowiedz = bezpieczny_komunikat(blad.smtp_error, nadawca, haslo)
            raise ValueError(
                f"WP odrzuciło logowanie (SMTP {blad.smtp_code}). Odpowiedź serwera: {odpowiedz}\n"
                "Sprawdź w WP: Opcje → IMAP/POP → włącz IMAP. "
                "Przy włączonym 2FA użyj hasła do programu pocztowego."
            ) from None
        yield smtp
    finally:
        # Zamknięcie połączenia nie może zamienić przyjętego maila w błąd wysyłki.
        with suppress(OSError):
            smtp.close()


def wyslij_wiadomosc(wiadomosc, nadawca, haslo):
    with sesja_smtp(nadawca, haslo) as smtp:
        smtp.send_message(wiadomosc)


def decyzja_po_bledzie(niepewny, plik_stanu=None):
    print(f"Postęp jest zapisany w {(plik_stanu or STATE_FILE).name}. Możesz wznowić po ponownym uruchomieniu.")
    if niepewny:
        print("Brak potwierdzenia ostatniego maila. Sprawdź u odbiorcy, czy go otrzymał.")
        print("BRAK — ponów ten mail po upewnieniu się, że nie dotarł.")
        print("WYSLANO — oznacz jako wysłany i przejdź dalej.")
        print("ZAKONCZ — zatrzymaj wysyłkę i zachowaj postęp.")
        opis = "Twoja decyzja (BRAK / WYSLANO / ZAKONCZ): "
        opcje = {"brak": "ponow", "wyslano": "pomin", "zakończ": "stop", "zakoncz": "stop"}
    else:
        print("PONOW — spróbuj ponownie po usunięciu przyczyny błędu.")
        print("ZAKONCZ — zatrzymaj wysyłkę i zachowaj postęp.")
        opis = "Twoja decyzja (PONOW / ZAKONCZ): "
        opcje = {"ponow": "ponow", "ponów": "ponow", "zakończ": "stop", "zakoncz": "stop"}
    while True:
        odpowiedz = input(opis).strip().lower()
        if odpowiedz in opcje:
            return opcje[odpowiedz]
        print("Nie rozpoznano odpowiedzi. Wpisz jedną z podanych opcji.")


def wyslij_kolejke(stan, nadawca, haslo, plik_stanu=None, tryb="2"):
    def zapisz():
        if plik_stanu is None:
            zapisz_stan(stan)
        else:
            zapisz_stan(stan, plik_stanu)

    kolejka = stan["kolejka"]
    numer_polaczenia = 0
    # Stan w_trakcie pozostały po zamknięciu procesu nie oznacza pewnej porażki.
    for numer, pozycja in enumerate(kolejka, start=1):
        if pozycja["status"] == "w_trakcie":
            print(f"Wiadomość {numer}/{len(kolejka)} ma niepotwierdzony status.")
            print(f"Dotyczy osoby na pozycji {numer} w pliku losowanie.json.")
            decyzja = decyzja_po_bledzie(True, plik_stanu)
            if decyzja == "stop":
                return 1
            pozycja["status"] = "wyslano" if decyzja == "pomin" else "oczekuje"
            zapisz()
    while any(p["status"] != "wyslano" for p in kolejka):
        biezaca = None
        try:
            with sesja_smtp(nadawca, haslo) as smtp:
                numer_polaczenia += 1
                print(f"Połączenie SMTP #{numer_polaczenia}: zalogowano. Wysyłka korzysta z tej samej sesji.")
                for pozycja in kolejka:
                    if pozycja["status"] == "wyslano":
                        continue
                    wiadomosc = odtworz_wiadomosc(stan, pozycja)
                    biezaca = pozycja
                    pozycja["status"] = "w_trakcie"
                    zapisz()  # Najpierw trwały zapis, dopiero potem sieć.
                    try:
                        smtp.send_message(wiadomosc)
                    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
                        pozycja["status"] = "oczekuje"  # Jednoznaczna odmowa serwera.
                        zapisz()
                        raise
                    pozycja["status"] = "wyslano"
                    zapisz()
                    biezaca = None
                    wyslano = sum(p["status"] == "wyslano" for p in kolejka)
                    print(f"Postęp: {wyslano}/{len(kolejka)} — przyjęte przez serwer pocztowy.")
        except (OSError, ValueError) as blad:
            niepewny = biezaca is not None and biezaca["status"] == "w_trakcie"
            wyslano = sum(p["status"] == "wyslano" for p in kolejka)
            print(f"Wysyłka zatrzymana. Potwierdzone przez serwer: {wyslano}/{len(kolejka)}.")
            if biezaca is not None:
                print(f"Sprawdź wiadomość do osoby na pozycji {kolejka.index(biezaca) + 1} w pliku losowanie.json.")
            print(f"Błąd: {opis_bledu_smtp(blad, nadawca, haslo, stan['uczestnicy'])}")
            decyzja = decyzja_po_bledzie(niepewny, plik_stanu)
            if decyzja == "stop":
                print(f"Zakończono bez dalszej wysyłki. Zapis zachowano; wybierz {tryb}, aby wznowić tę samą kolejkę.")
                return 1
            if biezaca is not None:
                biezaca["status"] = "wyslano" if decyzja == "pomin" else "oczekuje"
                zapisz()
    print(f"\nGotowe. Serwer przyjął wszystkie wiadomości: {len(kolejka)}/{len(kolejka)}.")
    return 0


def pokaz_wyniki(uczestnicy, pary):
    print("\n--- KTO KOMU KUPUJE PREZENT ---")
    print("Osoba kupująca → osoba otrzymująca prezent")
    for dawca, odbiorca in pary.items():
        print(f"{dawca} → {odbiorca}")
    print("\n--- ADRESY I WYNIKI W MAILACH ---")
    print("Adres osoby kupującej → nick osoby, której ma kupić prezent")
    for dawca, odbiorca in pary.items():
        print(f"{uczestnicy[dawca]} → {odbiorca}")


def utworz_wiadomosc(adres, odbiorca, nadawca=None):
    wiadomosc = EmailMessage()
    if nadawca is not None:
        wiadomosc["From"] = nadawca
    wiadomosc["To"] = adres
    wiadomosc["Subject"] = EMAIL_SUBJECT
    try:
        tresc = EMAIL_BODY_TEMPLATE.format(odbiorca=odbiorca, minimalna_wartosc_rp=MIN_GIFT_RP)
    except (KeyError, IndexError, ValueError):
        raise ValueError(
            "Popraw EMAIL_BODY_TEMPLATE w constants.py. Dostępne pola: {odbiorca} i {minimalna_wartosc_rp}."
        ) from None
    wiadomosc.set_content(tresc)
    return wiadomosc


def pokaz_wiadomosci(uczestnicy, pary):
    print("\n--- PEŁNE WIADOMOŚCI Z POWYŻSZEGO LOSOWANIA ---")
    for numer, (nick, odbiorca) in enumerate(pary.items(), start=1):
        wiadomosc = utworz_wiadomosc(uczestnicy[nick], odbiorca)
        print(f"\n--- Wiadomość {numer}/{len(pary)} ---")
        print(f"Do: {wiadomosc['To']}")
        print(f"Temat: {wiadomosc['Subject']}\n")
        print(wiadomosc.get_content())


def wyslij(uczestnicy, pary=None):
    with blokada_wysylki():
        print("\nWYSYŁKA WYNIKÓW LOSOWANIA")
        stan = wczytaj_stan(uczestnicy, nowe_po_awarii=True)
        restart = stan is not None and stan.get("status") == "wymaga_odtworzenia"
        if restart:
            print("Poprzednia wysyłka przerwała się po 9 z 10 maili; przydziały nie zostały zapisane.")
            print("Po potwierdzeniu odbędzie się NOWE LOSOWANIE dla wszystkich uczestników.")
            print("Każdy dostanie informację, że poprzedni wynik jest nieaktualny.")
            stan = None
        pozostalo = len(uczestnicy) if stan is None else sum(p["status"] != "wyslano" for p in stan["kolejka"])
        if pozostalo == 0:
            print("Wszystkie wiadomości z zapisanego losowania zostały już wysłane. Niczego nie wysyłam ponownie.")
            return 0
        if stan is None:
            print("Zostaną wylosowane nowe pary. Podgląd z menu Testy nie jest używany do wysyłki.")
        else:
            print("Wznawiam zapisane losowanie. Wiadomości już wysłane zostaną pominięte.")
        print("Wyniki pozostaną ukryte w konsoli. Losowanie i postęp będą zapisane do wznowienia.")
        if not potwierdz_wysylke(f"Do wysłania: {pozostalo} z {len(uczestnicy)} wiadomości z wynikami losowania."):
            print("Anulowano wysyłkę. Istniejący zapis pozostaje bez zmian.")
            return 0
        nadawca, haslo = wczytaj_env()
        if stan is None:
            stan = utworz_stan(uczestnicy, pary if pary is not None else losuj(uczestnicy), nadawca)
            zapisz_stan(stan)
        elif stan["nadawca"] != nadawca:
            raise ValueError("Adres nadawcy różni się od zapisu. Przywróć go w .env przed wznowieniem.")
        return wyslij_kolejke(stan, nadawca, haslo)


def wyslij_testowy_mail():
    print("\nTEST POCZTY — JEDEN ODBIORCA")
    print(f"Do: {SINGLE_TEST_RECIPIENT}\nTemat: {SINGLE_TEST_SUBJECT}\nTreść: {SINGLE_TEST_BODY}")
    if not potwierdz_wysylke("Zostanie wysłany 1 prawdziwy mail testowy na powyższy adres."):
        print("Anulowano wysyłkę maila testowego.")
        return
    nadawca, haslo = wczytaj_env()
    wiadomosc = EmailMessage()
    wiadomosc["From"] = nadawca
    wiadomosc["To"] = SINGLE_TEST_RECIPIENT
    wiadomosc["Subject"] = SINGLE_TEST_SUBJECT
    wiadomosc.set_content(SINGLE_TEST_BODY)
    wyslij_wiadomosc(wiadomosc, nadawca, haslo)
    print(f"Wysłano wiadomość testową na {SINGLE_TEST_RECIPIENT}.")


def wyslij_test_do_wszystkich(uczestnicy):
    with blokada_wysylki(TEST_STATE_FILE):
        print("\nTEST POCZTY — WSZYSCY UCZESTNICY")
        stan = wczytaj_stan(uczestnicy, TEST_STATE_FILE, test_grupowy=True)
        if stan is not None and all(p["status"] == "wyslano" for p in stan["kolejka"]):
            print("Poprzedni test jest zakończony. Potwierdzenie wyśle nowy mail testowy do każdej osoby.")
            stan = None  # Zakończony test można powtórzyć po nowym potwierdzeniu.
        pozostalo = len(uczestnicy) if stan is None else sum(p["status"] != "wyslano" for p in stan["kolejka"])
        if stan is None:
            print(f"Temat: {TEST_SUBJECT}\nTreść: {TEST_BODY}")
        else:
            print("Wznawiam test z wcześniej zapisanymi tematami i treściami wiadomości.")
            for pozycja in stan["kolejka"]:
                if pozycja["status"] != "wyslano":
                    print(f"Do: {uczestnicy[pozycja['nick']]}\nTemat: {pozycja['temat']}\nTreść: {pozycja['tresc']}")
        print(f"Odbiorcy: {len(uczestnicy)} osób z losowanie.json. Każda otrzyma osobny mail.")
        print("Ten test sprawdza wysyłkę. Nie zawiera wyników losowania.")
        opis = "Nowy test" if stan is None else "Wznowienie testu"
        if not potwierdz_wysylke(f"{opis}: rzeczywista wysyłka {pozostalo}/{len(uczestnicy)} wiadomości do uczestników."):
            print("Anulowano wysyłkę testową.")
            return 0
        nadawca, haslo = wczytaj_env()
        if stan is None:
            stan = {"wersja": 1, "rodzaj": "test_grupowy", "uczestnicy": uczestnicy.copy(),
                    "nadawca": nadawca, "kolejka": [
                        {"nick": nick, "status": "oczekuje", "message_id": make_msgid(domain=SMTP_DOMAIN),
                         "temat": TEST_SUBJECT, "tresc": TEST_BODY + "\n"} for nick in uczestnicy]}
            zapisz_stan(stan, TEST_STATE_FILE)
        elif stan["nadawca"] != nadawca:
            raise ValueError("Adres nadawcy różni się od zapisu. Przywróć go w .env przed wznowieniem.")
        return wyslij_kolejke(stan, nadawca, haslo, TEST_STATE_FILE, tryb="1 → 3 (Testy → Test do wszystkich)")


def wybierz_test():
    print("\nTESTY\n")
    print("1. Podgląd losowania                 [BEZ WYSYŁKI]")
    print("   Pokaż próbne pary, adresy i pełne treści maili. Wyniki nie są zapisywane.\n")
    print("2. Wyślij test do mnie               [WYSYŁA 1 MAIL]")
    print(f"   Adres: {SINGLE_TEST_RECIPIENT}. Temat: {SINGLE_TEST_SUBJECT}.\n")
    print("3. Wyślij test do wszystkich         [WYSYŁA MAILE]")
    print(f"   Każdy uczestnik dostanie mail testowy: {TEST_SUBJECT}.\n")
    print("0. Wróć do menu głównego\n")
    print("Wysłanie maili testowych wymaga potwierdzenia TAK.")
    while True:
        wybor = input("Wybierz test [0–3]: ").strip().lower()
        if wybor == "0":
            return None
        if wybor in ("1", "testowy"):
            return "testowy"
        if wybor in ("2", "test maila"):
            return "test maila"
        if wybor in ("3", "test grupowy"):
            return "test grupowy"
        print("Nie ma takiej opcji. Wpisz 0, 1, 2 lub 3.")


def wybierz_tryb():
    while True:
        print("\nMIKOŁAJKOWE LOSOWANIE\n")
        print("1. Testy")
        print("   Otwórz podgląd losowania lub sprawdź wysyłanie maili.\n")
        print("2. Wyślij wyniki losowania           [PRODUKCJA]")
        print("   Wyślij uczestnikom ich wyniki po potwierdzeniu TAK.")
        print("   Jeśli wysyłka została przerwana, wznów zapisany postęp.\n")
        print("0. Zakończ program\n")
        wybor = input("Wybierz opcję [0–2]: ").strip().lower()
        if wybor == "0":
            return "koniec"
        if wybor in ("1", "testy"):
            test = wybierz_test()
            if test is not None:
                return test
        elif wybor in ("2", "produkcyjny"):
            return "produkcyjny"
        else:
            print("Nie ma takiej opcji. Wpisz 0, 1 lub 2.")


def main():
    plik_stanu, tryb_wznowienia = None, None
    try:
        tryb = wybierz_tryb()
        if tryb == "koniec":
            print("Zakończono program.")
            return 0
        if tryb == "produkcyjny":
            plik_stanu, tryb_wznowienia = STATE_FILE, "2"
        if tryb == "test grupowy":
            plik_stanu, tryb_wznowienia = TEST_STATE_FILE, "1 → 3 (Testy → Test do wszystkich)"
        if tryb == "test maila":
            wyslij_testowy_mail()
            return 0
        uczestnicy = wczytaj_uczestnikow()
        if tryb == "test grupowy":
            return wyslij_test_do_wszystkich(uczestnicy)
        if tryb == "produkcyjny":
            return wyslij(uczestnicy)
        pary = losuj(uczestnicy)
        print(f"\nPODGLĄD LOSOWANIA — {len(uczestnicy)} uczestników")
        print("To próbne losowanie: bez logowania do poczty, wysyłki i zapisu wyników.")
        print("Wysyłka produkcyjna korzysta z osobnego losowania. Poniżej listy i maile z tej samej próby.")
        pokaz_wyniki(uczestnicy, pary)
        pokaz_wiadomosci(uczestnicy, pary)
        print("Koniec podglądu. Żaden mail nie został wysłany.")
    except BladZapisu as blad:
        print(f"Błąd: {blad}")
        return 1
    except (smtplib.SMTPException, OSError):
        print("Błąd odczytu pliku lub połączenia z pocztą.")
        if plik_stanu is not None and plik_stanu.exists():
            print(f"Zachowaj {plik_stanu.name}. Wybierz opcję {tryb_wznowienia}, aby wrócić do zapisanej wysyłki.")
        return 1
    except ValueError as blad:
        print(f"Błąd: {blad}")
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nPrzerwano program.")
        if plik_stanu is not None and plik_stanu.exists():
            print(f"Zachowaj {plik_stanu.name}. Wybierz opcję {tryb_wznowienia}, aby wrócić do zapisanej wysyłki.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
