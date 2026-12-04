# Zgłoszenia serwisowe (uproszczony odpowiednik ms.xerolux.pl)

Każda maszyna ma swoją stronę zgłoszenia z wpisanymi danymi (producent, model, numer seryjny,
nr wewnętrzny, lokalizacja) i kod QR do naklejenia na urządzenie. Zgłaszający skanuje kod,
wpisuje opis problemu, poprawia lokalizację, jeśli maszyna stoi gdzie indziej, i wysyła.

## Co jest w środku

| Dla kogo | Funkcja |
|---|---|
| Każdy | Strona maszyny z QR (`/m/<kod>`): opis problemu + lokalizacja + kontakt. Bez logowania. |
| Każdy | Ogólny formularz zgłoszenia (`/zgloszenie`); po wpisaniu znanego numeru seryjnego model uzupełnia się sam. |
| Każdy | Status zlecenia: link po wysłaniu albo numer + e-mail/telefon (`/status`). |
| Każdy | Dane firmy po NIP (przycisk „Pobierz dane”, publiczny wykaz podatników VAT MF, bez klucza). |
| Zalogowany | Dane kontaktowe i firmowe wpisują się same; „Moje konto” z listą zgłoszeń. |
| Administrator | Zlecenia (statusy, notatka widoczna dla zgłaszającego), maszyny, import xlsx, naklejki QR w PDF, klienci, użytkownicy. |

Zmiana lokalizacji w zgłoszeniu od razu aktualizuje lokalizację maszyny (zlecenie ma znacznik „zmieniona”).

## Uruchomienie lokalne (Windows)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m flask --app run create-admin --email twoj@adres.pl
.venv\Scripts\python run.py
```

Aplikacja działa pod http://127.0.0.1:5000, a panel admina pod http://127.0.0.1:5000/admin.
Baza SQLite leży w `instance/serwis.sqlite`.

## Import maszyn i naklejki QR

1. Panel admina → **Klienci**: dodaj klienta (wpisz NIP → „Pobierz dane”). Np. osobno każdy zakład: Kirchhoff Mielec, Gliwice, Gniezno.
2. **Import z xlsx**: wybierz plik i klienta. Kolumny rozpoznawane po nagłówkach:
   Numer seryjny (wymagany), Producent, Model, Nr wewnętrzny, Lokalizacja (STOI). Pasuje plik `drukarki_lokalizacje.xlsx`.
3. **Maszyny i naklejki QR**: odfiltruj albo zaznacz maszyny → wybierz arkusz etykiet → „Drukuj”. Dostajesz PDF A4.

Ponowny import tego samego pliku aktualizuje dane maszyn i **nie zmienia adresów stron**, więc wydrukowane naklejki dalej działają.
Lokalizacja z pliku nie nadpisuje lokalizacji poprawionej przez zgłaszających, chyba że zaznaczysz „Nadpisz lokalizację”.

Z linii poleceń:
```powershell
.venv\Scripts\python -m flask --app run import-machines ..\bazy\drukarki_lokalizacje.xlsx --client-id 1
```

> **Przed drukiem naklejek ustaw `BASE_URL`** w pliku `.env` na docelowy adres (np. `https://serwis.xerolux.pl`).
> Kod QR zawiera pełny adres, więc naklejki wydrukowane z `127.0.0.1` nie zadziałają.

## Konfiguracja

Skopiuj `.env.example` do `.env`. Najważniejsze ustawienia:
- `BASE_URL`: publiczny adres aplikacji (do kodów QR i linków w mailach).
- `COMPANY_*`: dane serwisu wyświetlane na stronie i naklejkach.
- `SERVICE_EMAIL` + `SMTP_*`: powiadomienie o każdym nowym zleceniu i potwierdzenie dla zgłaszającego. Bez SMTP zlecenia trafiają tylko do panelu.

## Wdrożenie na serwer

Potrzebny jest hosting z Pythonem 3.10+ (VPS albo hosting z obsługą aplikacji Python/WSGI).
Zwykły hosting tylko z PHP nie wystarczy.

```bash
pip install -r requirements.txt
waitress-serve --host 127.0.0.1 --port 8000 run:app      # albo: gunicorn -w 2 run:app
```

Przed aplikacją postaw nginx/Apache z HTTPS (Let's Encrypt), który przekazuje ruch na port 8000.
Kopia zapasowa = kopia katalogu `instance/` (baza i klucz sesji).

## Testy

```powershell
.venv\Scripts\python tests\test_app.py
```

## Co dalej (poza tym MVP)

- Przesyłanie zleceń do Menadżera Serwisu (baza Firebird `BAZAMS.FDB`), zamiast obsługi w osobnym panelu.
- Zdjęcia/załączniki w zgłoszeniu.
- Dane firmy z GUS (BIR, wymaga darmowego klucza z GUS) dla firm spoza wykazu VAT.
- Reset hasła mailem (wymaga skonfigurowanego SMTP).
