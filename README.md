# GenAI Reporting Dashboard

The dashboard fetches Inbenta Reporting API data on the backend and serves a plain HTML, CSS, and JavaScript frontend. The backend uses only the Python standard library.

## Project layout

- `app.py` — small WSGI application and local development server.
- `passenger_wsgi.py` — cPanel/Passenger WSGI entry point.
- `backend/config.py` — API configuration and `.env` loading.
- `backend/inbenta.py` — authentication, request signing, and paginated API requests.
- `backend/analytics.py` — Q&A filtering, grouping, product/topic classification, and counts.

Medinfo.Global@merz.com,jsantos@alphanumeric.com,
- `backend/errors.py` — backend API error type.
- `static/` — dashboard HTML, CSS, JavaScript, and logo.

## Configure and run locally

Set `INBENTA_API_KEY`, `INBENTA_SECRET`, and `INBENTA_SIGNATURE` in the project-root `.env` file. `INBENTA_SIGNATURE` is the Reporting API signature key from Inbenta administration; it differs from the API secret. `INBENTA_API_SIGNATURE_KEY` is also accepted as an alias. Environment variables take precedence over `.env`. Never put credentials in frontend files or commit them to source control.

```powershell
py -3.12 app.py
```

Open `http://127.0.0.1:8000`.

## cPanel deployment

1. In **cPanel → Setup Python App**, create a Python application and choose a Python version supported by the account (Python 3.10 or later).
2. Set the application root to this project directory, preferably outside `public_html`, and select the domain/URL where it should run.
3. Upload the project files, including `passenger_wsgi.py`, `app.py`, the `backend/` package, and the complete `static/` directory. Do not upload `.env` into a publicly served directory.
4. Add `INBENTA_API_KEY`, `INBENTA_SECRET`, and `INBENTA_SIGNATURE` as application environment variables in cPanel. Alternatively, place `.env` in the private application root with restricted file permissions.
5. Set the WSGI startup file to `passenger_wsgi.py` and the callable/entry point to `application`. Restart the Python application from cPanel after changing files or environment variables.

No third-party Python packages or database are required.

## Reporting data flow

The WSGI route `/api/dashboard` calls the backend analytics module. The backend requests a short-lived token from `https://api.inbenta.io/v1/auth`, then signs Reporting API requests with the token and API key. The token is cached in application memory until shortly before expiry.

The **All** filter requests both environments as `env=production,development`; other filters request only the selected environment. Requests include `env`, `properties`, `offset`, and `length`, and are signed after the final URL is built. Pagination follows `total_count`. The backend keeps only `GENERATIVE_AI_ANSWER` and `INVALID_GENERATIVE_AI_ANSWER`, deduplicates on `session_id + log_id + key`, groups by session, and computes product/topic counts from the resulting Q&A records.

See Inbenta's [API Authorization](https://developers.inbenta.io/authorization/api-authorization/auth-api-overview) and [request signing](https://developers.inbenta.io/authorization/api-authorization/signing-api-requests) documentation.

## Tests

```powershell
py -3.12 -m unittest
```
