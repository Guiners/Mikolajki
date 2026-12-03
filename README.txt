MIKOŁAJKOWY LOSOWATOR

Uruchom main.py przyciskiem Run w PyCharmie albo:
.\.venv\Scripts\python.exe main.py

MENU GŁÓWNE
1. Testy: otwiera podmenu opisane poniżej.
2. Wyślij wyniki losowania [WYSYŁA MAILE]: nowe losowanie, jeśli nie ma zapisu.
   Istniejący zapis jest
   wznawiany, a wysłane wiadomości są pomijane. Jedno TAK zatwierdza całą kolejkę.
   Jedno połączenie i jedno logowanie do WP obsługuje wszystkie pozostałe maile.
   Nowe połączenie jest potrzebne tylko przy wznowieniu po błędzie.
0. Zakończ program.

PODMENU TESTY (najpierw wybierz 1 w menu głównym)
1. Podgląd losowania [BEZ WYSYŁKI]: próbne losowanie i dwie listy
   (osoba kupująca -> osoba otrzymująca prezent, e-mail -> nick), a następnie
   adresy, tematy i pełne treści wiadomości z tego samego losowania.
   Bez logowania do poczty, wysyłki i zapisywania wyników.
   Wyniki tej próby nie są używane później w produkcji.
2. Wyślij test do mnie [WYSYŁA 1 MAIL]: po TAK wysyła temat Test i treść test
   na robert.kozak26@gmail.com.
3. Wyślij test do wszystkich [WYSYŁA MAILE]: osobny mail do każdej osoby z losowanie.json.
   Temat: TEST KURWA TEST
   Treść: DZIURUJ DZIURUJ DZIURUJ DZIURUJ
   Jedno TAK potwierdza całą kolejkę; jedno logowanie obsługuje wszystkie maile.
   Postęp trafia do osobnego pliku postep_testu_grupowego.json. Po błędzie
   wybierz ponownie Testy -> 3, żeby wznowić. Po zakończonym teście Testy -> 3
   i TAK rozpoczyna nową wysyłkę testową do wszystkich.
0. Wróć do menu głównego.
Testy nie zmieniają zapisu produkcyjnego. Test wysyłki do wszystkich nie losuje par.
Przed wysyłką wpisz TAK, aby zatwierdzić całość, albo Enter, aby anulować.

PLIKI
constants.py — tematy i szablony maili, wartość prezentu, adres testowy,
ustawienia SMTP i ścieżki plików. Po edycji uruchom program ponownie.
losowanie.json — lista uczestników: nick -> e-mail.
.env — SMTP_EMAIL (adres @wp.pl) i SMTP_PASSWORD.
postep_wysylki.json — trwały zapis przydziałów, treści maili i statusów.
Nie otwieraj zapisu, jeśli nie chcesz poznać par. Nie zawiera hasła do poczty.
postep_wysylki.lock — blokada równoczesnego uruchomienia produkcji.
postep_testu_grupowego.json — osobny zapis postępu testu do wszystkich (Testy -> 3).
Pliki z danymi prywatnymi są wykluczone z Gita.

EDYCJA WIADOMOŚCI
EMAIL_SUBJECT — temat maila z wynikiem losowania.
EMAIL_BODY_TEMPLATE — treść; zachowaj {odbiorca}, aby wstawić wylosowany nick.
MIN_GIFT_RP — kwota podstawiana za {minimalna_wartosc_rp}.
SINGLE_TEST_RECIPIENT, SINGLE_TEST_SUBJECT, SINGLE_TEST_BODY — test do jednej osoby.
TEST_SUBJECT, TEST_BODY — test do wszystkich.
Zmiany treści dotyczą nowych wysyłek. Wznowienie korzysta z treści zapisanych
w pliku postępu, żeby uczestnicy tej samej akcji dostali spójne wiadomości.

ZAPIS I WZNOWIENIE
Przed pierwszym połączeniem zapisujemy całe losowanie. Przed każdym mailem
zapisujemy status w_trakcie, a po przyjęciu przez serwer — wyslano. Zapis jest
atomowo zastępowany. Błąd zapisu zatrzymuje dalszą wysyłkę.
Po ponownym uruchomieniu wybierz 2: program użyje tego samego przydziału i treści.
Po wysłaniu całości ponowny start niczego nie wyśle.
Nie usuwaj postep_wysylki.json i nie zmieniaj uczestników w trakcie akcji.

Po błędzie możesz wpisać PONOW lub ZAKONCZ. Zapis pozostaje na dysku.
Jeżeli połączenie urwało się podczas wysyłania, nie zawsze wiadomo, czy serwer
przyjął maila. Program nie ponawia go w ciemno. Sprawdź u odbiorcy wiadomości
wskazanej numerem (kolejność z pliku uczestników), a następnie wybierz:
BRAK — po sprawdzeniu, że nie wysłano; ponów ten sam mail.
WYSLANO — po potwierdzeniu, że wysłano; przejdź dalej.
ZAKONCZ — zachowaj zapis i wróć później.
Przyjęcie przez serwer nie gwarantuje dostarczenia do folderu Odebrane.

DIAGNOSTYKA WYSYŁKI
Numer połączenia SMTP pojawia się po zalogowaniu. Cała kolejka korzysta z jednej
sesji; po błędzie PONOW otwiera nową sesję i pomija wysłane wiadomości.
Przy błędzie program pokazuje typ wyjątku, kod SMTP (jeśli serwer go podał)
i odpowiedź serwera. Hasło, adresy i nicki są ukrywane. Te informacje pozwalają
odróżnić odrzucenie nadawcy, odbiorcy lub treści od utraty połączenia.
Sam licznik 9/10 nie dowodzi konkretnego limitu WP. W pliku postępu nie ma
historii błędów; komunikat należy zachować z konsoli, jeśli problem powróci.

NOWE LOSOWANIE PO STAREJ WYSYŁCE 9/10
Poprzedni program zakończył się bez zapisu przydziałów. Dziewięć maili zostało
przyjętych, a dziesiąty nie został wysłany (błąd nastąpił przy logowaniu).
Opcja 2 rozpoznaje ten zapis i przed potwierdzeniem wyjaśnia, że rozpocznie
NOWE LOSOWANIE dla wszystkich. Enter pozostawia poprzedni zapis bez zmian.
TAK zatwierdza nowe pary oraz wysyłkę do wszystkich, również wcześniejszych odbiorców.
Domyślny temat nowej wiadomości: NOWE LOSOWANIE — Mikołajki.
Treść wyjaśnia, że poprzedni wynik należy zignorować i obowiązuje nowy.
Nowe przydziały i postęp są zapisywane przed połączeniem z pocztą.
W razie kolejnej awarii opcja 2 wznawia już to nowe losowanie.
Kopie w folderze Wysłane zależą od serwera; skrypt nie zapisuje ich przez IMAP.

KONFIGURACJA WP
Zaloguj się w przeglądarce, włącz Opcje -> IMAP/POP -> IMAP i wyślij pierwszą
wiadomość z wersji przeglądarkowej. Przy włączonym 2FA użyj hasła aplikacji WP.
Serwer: smtp.wp.pl, port 465, SSL. Adresy odbiorców mogą być w dowolnej poczcie.
