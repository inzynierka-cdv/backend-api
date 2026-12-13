# backend-api

Backend aplikacji webowej (FastAPI). Odpowiada za:
- użytkowników: hasło i logowanie przez Google;
- profil firmy, pobierany z rejestrów MF, KRS i CEIDG;
- preferencje projektu i shortlistę;
- dopasowanie firmy do naborów.

Nabory czyta z `loader-api` (`GET /offers`).

## Uruchomienie

```bash
cp .env.example .env
docker compose up --build
```

- API: http://localhost:8080, dokumentacja: http://localhost:8080/docs
- Postgres: `localhost:5432`, pgAdmin: http://localhost:8081
- Lista naborów wymaga działającego `loader-api` (jego compose na porcie 8000). Bez niego `/calls` zwraca 503.

## Testy

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

## Endpointy

| Prefiks | Co |
|---|---|
| `/users` | rejestracja, logowanie (hasło, Google), wylogowanie, `/me` (szczegóły w [README google-outh.md](README%20google-outh.md)) |
| `/companies` | `GET /lookup` (NIP/REGON/KRS w rejestrach), `GET/PUT/DELETE /me` |
| `/preferences` | `GET/PUT /me` – opis projektu i kryteria |
| `/shortlist` | zapisane nabory |
| `/calls` | lista naborów z dopasowaniem, `/matches`, `/{id}`, `/{id}/match` |
| `/health` | healthcheck |

## Konfiguracja

Zmienne środowiskowe (wzór w `.env.example`):
- `DATABASE_URL`: bez niej dane są tylko w pamięci;
- `JWT_SECRET`: bez niego klucz jest losowany przy starcie;
- `ALLOWED_ORIGINS`, `COOKIE_SECURE`;
- `GOOGLE_CLIENT_ID`: pusty wyłącza logowanie przez Google;
- `CEIDG_API_TOKEN`;
- `LOADER_API_URL`.

## Wdrożenie

Push na `main` buduje obraz i wdraża go na `vm-api` (wspólny workflow z repo `deploy`). Na produkcji API jest
dostępne pod `https://<host>/api/` za nginxem, razem z frontendem.


