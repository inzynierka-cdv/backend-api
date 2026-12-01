Struktura (użytkownicy i Google)
app/
  main.py
  core/
    config.py          ustawienia, w tym google_client_id
    security.py        tokeny JWT
    google.py          weryfikacja ID tokenu od Google
  users/
    router.py          /users/register, login, google, logout, me
    service.py         rejestracja, logowanie, login_with_google
    repository.py      użytkownicy i lista unieważnionych tokenów (w pamięci)
    dependencies.py    get_current_user, get_token, get_google_verifier
    models.py, schemas.py, exceptions.py
tests/                 49 testów (pytest)
Uruchomienie
powershell
pip install -r requirements.txt
uvicorn app.main:app --reload

Dokumentacja: http://localhost:8000/docs, schemat OpenAPI: http://localhost:8000/openapi.json

Testy: python -m pytest tests

Zmienne konfiguracyjne (nazwy jak pola w settings, wzór w .env.example): JWT_SECRET, GOOGLE_CLIENT_ID i ustawienia cookie. Pusty GOOGLE_CLIENT_ID oznacza wyłączone logowanie przez Google (endpoint zwraca 503).

Endpointy
Metoda	Ścieżka	Opis
POST	/users/register	rejestracja (email, password), 201 lub 409
POST	/users/login	logowanie hasłem; ustawia cookie i zwraca dane użytkownika plus access_token, token_type, expires_in
POST	/users/google	logowanie przez Google; body {"id_token": "..."}, odpowiedź jak z /users/login
POST	/users/logout	unieważnia token (z cookie lub nagłówka), 204
GET	/users/me	dane zalogowanego użytkownika

Uwierzytelnienie: cookie HttpOnly albo nagłówek Authorization: Bearer <access_token>. Nagłówek ma pierwszeństwo.

Błędy /users/google (kod w detail.code):

Status	Kod	Znaczenie
401	invalid_google_token	zły podpis, wygasły token albo token dla innej aplikacji
403	google_email_not_verified	Google nie potwierdziło adresu email
409	google_account_conflict	ten email jest już połączony z innym kontem Google
503	google_not_configured	brak GOOGLE_CLIENT_ID
503	google_unavailable	nie udało się pobrać kluczy Google
Jak działa logowanie przez Google
Front dostaje od Google ID token i wysyła go na POST /users/google.
Backend (core/google.py) sprawdza podpis, wystawcę, ważność i odbiorcę (aud musi być równe GOOGLE_CLIENT_ID). Samemu tokenowi z frontu nie wierzy.
AuthService.login_with_google(google_id, email, email_verified):
znane konto Google: loguje,
nowy użytkownik z potwierdzonym emailem: tworzy konto bez hasła,
istniejące konto z hasłem i ten sam email: łączy konto z Google i usuwa hasło (rejestracja nie weryfikuje emaila, więc ktoś mógł założyć konto na cudzy adres; po połączeniu takie hasło nie daje już dostępu),
niepotwierdzony email: odmowa, nic nie jest tworzone ani łączone.
Konto utworzone przez Google nie ma hasła i nie da się na nie zalogować hasłem.
Backend wydaje własny JWT, tak samo jak przy logowaniu hasłem.

Model User: password_hash jest nullable, doszła kolumna google_id (unikalna, nullable).
