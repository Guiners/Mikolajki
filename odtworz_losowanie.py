"""Odtworzenie poprzedniej wysyłki 9/10 na podstawie maili uczestników. Bez wysyłania."""

import json

import main
from constants import RECOVERED_ASSIGNMENTS_FILE


PLIK_PRZYDZIALOW = RECOVERED_ASSIGNMENTS_FILE


def odtworz(uczestnicy, marker, odzyskane, nadawca):
    if (not isinstance(marker, dict) or marker.get("status") != "wymaga_odtworzenia"
            or marker.get("uczestnicy") != uczestnicy
            or marker.get("potwierdzonych_wysylek") != len(uczestnicy) - 1):
        raise ValueError("Brak zgodnego zapisu przerwanej wysyłki. Nie zmieniono postępu.")
    kolejnosc = list(marker["uczestnicy"])
    if not isinstance(odzyskane, dict) or set(odzyskane) != set(kolejnosc[:-1]):
        raise ValueError("Podaj przydziały dokładnie tych dziewięciu osób, które są w przygotowanym pliku.")
    cele = list(odzyskane.values())
    if (not all(isinstance(cel, str) and cel in uczestnicy for cel in cele)
            or len(set(cele)) != len(cele)
            or any(nick == cel for nick, cel in odzyskane.items())):
        raise ValueError("Uzupełnij prawdziwe nicki z otrzymanych maili. Nie mogą się powtarzać ani wskazywać kupującego.")
    brakujacy = (set(uczestnicy) - set(cele)).pop()
    ostatni = kolejnosc[-1]
    if ostatni == brakujacy:
        raise ValueError("Podane przydziały prowadzą do wylosowania siebie. Sprawdź je; nie zmieniono postępu.")
    pary = {nick: odzyskane[nick] for nick in kolejnosc[:-1]}
    pary[ostatni] = brakujacy
    stan = main.utworz_stan(uczestnicy, pary, nadawca)
    for pozycja in stan["kolejka"][:-1]:
        pozycja["status"] = "wyslano"
    return stan


def uruchom():
    try:
        with main.blokada_wysylki():
            marker = json.loads(main.STATE_FILE.read_text(encoding="utf-8-sig"))
            odzyskane = json.loads(PLIK_PRZYDZIALOW.read_text(encoding="utf-8-sig"),
                                   object_pairs_hook=main.slownik_bez_powtorzen)
            uczestnicy = main.wczytaj_uczestnikow()
            nadawca, _ = main.wczytaj_env()
            stan = odtworz(uczestnicy, marker, odzyskane, nadawca)
            main.zapisz_stan(stan)
        print("Odtworzono przydział. Zapisano 9 wysłanych wiadomości i 1 oczekującą.")
        print("Uruchom main.py i wybierz 2, aby wysłać wyłącznie brakującą wiadomość.")
        return 0
    except (OSError, json.JSONDecodeError):
        print("Nie można odczytać plików odtworzenia. Niczego nie wysłano.")
    except (ValueError, main.BladZapisu) as blad:
        print(f"Błąd: {blad}")
    return 1


if __name__ == "__main__":
    raise SystemExit(uruchom())
