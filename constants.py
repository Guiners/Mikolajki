"""Edytowalne ustawienia programu. Po zmianach uruchom program ponownie.

Hasło i adres nadawcy pozostają w .env, a uczestnicy w losowanie.json.
Zapisana wysyłka zachowuje swoje treści; zmiany dotyczą nowych wysyłek.
"""

from pathlib import Path


# Wiadomość z wynikiem losowania.
EMAIL_SUBJECT = "NOWE LOSOWANIE — Mikołajki"
MIN_GIFT_RP = 1300
# {odbiorca} zostanie zastąpiony wylosowanym nickiem z JSON-a.
# {minimalna_wartosc_rp} pobiera wartość z MIN_GIFT_RP.
EMAIL_BODY_TEMPLATE = (
    "Bokiem, sąsiedzie!\n\n"
    "NOWE LOSOWANIE — poprzedni wynik jest nieaktualny.\n"
    "Wylosowałeś użytkownika: {odbiorca}.\n"
    "Kup mu skina na mikołajki! Minimum: około {minimalna_wartosc_rp} RP.\n\n"
    "Bokieeem z Tobą!\n"
)

# Test poczty do jednej osoby (Testy → 2).
SINGLE_TEST_RECIPIENT = "robert.kozak26@gmail.com"
SINGLE_TEST_SUBJECT = "Test"
SINGLE_TEST_BODY = "test"

# Test poczty do wszystkich uczestników (Testy → 3).
TEST_SUBJECT = "TEST KURWA TEST"
TEST_BODY = "DZIURUJ DZIURUJ DZIURUJ DZIURUJ"

# Połączenie z pocztą WP przez SSL.
SMTP_HOST = "smtp.wp.pl"
SMTP_PORT = 465
SMTP_TIMEOUT = 30
SMTP_DOMAIN = "wp.pl"

# Pliki programu, niezależnie od katalogu, z którego go uruchomisz.
FOLDER = Path(__file__).resolve().parent
ENV_FILE = FOLDER / ".env"
PARTICIPANTS_FILE = FOLDER / "losowanie.json"
STATE_FILE = FOLDER / "postep_wysylki.json"
TEST_STATE_FILE = FOLDER / "postep_testu_grupowego.json"
RECOVERED_ASSIGNMENTS_FILE = FOLDER / "odzyskane_przydzialy.json"
