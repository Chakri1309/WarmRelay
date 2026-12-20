# WarmRelay

**Intelligent winter donation and delivery coordination platform — India-first.**

WarmRelay connects donors, NGOs/shelters and volunteers to get winter essentials
(blankets, jackets, sweaters, caps, socks, food, or any custom item) to people
who need them. India-first pilot starting in Hyderabad, with a local development
mode and a serverless AWS deployment (SAM).

## Why this stands out

- **Real problem**: Winter donations pile up while shelters don't know what's
  available nearby; volunteers duplicate pickups and miss urgent requests.
- **Intelligent Allocation Engine**: Scores open NGO requests by urgency, distance,
  quantity and fair distribution — not just "nearest shelter gets everything."
- **Duplicate-claim prevention**: Atomic DynamoDB conditional writes ensure two
  volunteers cannot reserve the same donation bundle.
- **Verified delivery**: A unique delivery code confirms supplies reached the
  shelter; donors are notified when delivery is confirmed.
- **Genuine AWS integration**: API Gateway → Lambda → DynamoDB, Cognito auth,
  an S3 bucket for donation images, SNS notifications, CloudWatch logs and
  CloudFront for HTTPS frontend hosting.

## Project structure

```
warmrelay/
├── backend/                 # Flask backend + business logic (Lambda CodeUri)
│   ├── run.py               # Local development entry point
│   ├── handler.py           # AWS Lambda entry point (API Gateway -> serverless-wsgi -> Flask)
│   ├── requirements.txt     # Runtime dependencies bundled into the Lambda package
│   └── app/
│       ├── __init__.py      # App factory, wires repos + services
│       ├── config.py        # Environment configuration
│       ├── validation.py    # Input validation helpers (quantity, text)
│       ├── models/          # Dataclass models (user, donation, request, allocation, delivery)
│       ├── routes/          # Flask blueprints (auth, donations, requests, allocations, deliveries)
│       ├── services/        # matching_engine.py, allocation_service.py, notification_service.py
│       ├── repositories/    # Database-independent repo interfaces + DynamoDB impl
│       └── infrastructure/  # dynamodb.py, s3.py, cognito.py, google_auth.py, sns.py
├── frontend/                # HTML/CSS/JS single-page application
│   ├── index.html
│   ├── css/style.css
│   ├── js/{api,app}.js
│   └── images/
├── infrastructure/          # AWS SAM template.yaml (single stack: CloudFront, S3, API Gateway, Lambda, DynamoDB, Cognito, SNS)
├── docs/architecture.md
├── tests/                   # Pytest tests (run from the repo root)
├── local_data/              # Local JSON storage (git-ignored; outside backend/ so it is never packaged for Lambda)
├── test_e2e.py              # End-to-end API walkthrough against a running server
├── requirements.txt         # Local development + test dependencies
├── .env.example             # Copy to .env and fill in values (.env is git-ignored)
├── .gitignore
└── README.md
```

## Tech stack

| Layer | Local development | Production (AWS) |
|-------|-------------------|------------------|
| Language | Python 3.12 | Python 3.12 |
| Backend | Flask | Flask on AWS Lambda |
| API | Flask routes | Amazon API Gateway |
| Database | JSON files (optional DynamoDB Local) | Amazon DynamoDB |
| Auth | Signed session tokens (HMAC, 7-day expiry) | Amazon Cognito ID tokens (RS256 via JWKS) |
| Storage | Local uploads folder | Amazon S3 (bucket provisioned; image upload UI not enabled yet) |
| Notifications | Console log | Amazon SNS topic |
| Maps | Leaflet + OpenStreetMap | Leaflet + OpenStreetMap |
| Hosting | `flask run` | S3 + CloudFront (frontend), Lambda (backend) |
| IaC | — | AWS SAM (`template.yaml`) |

## Getting started (local)

1. Clone / unzip the project and open a terminal in `warmrelay/`.
2. Create and activate a virtual environment:

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# macOS/Linux
source venv/bin/activate
```

3. Install dependencies:

```bash
pip install -r requirements.txt
```

4. Copy the example environment file:

```bash
copy .env.example .env      # Windows
cp .env.example .env        # macOS/Linux
```

Set `USE_LOCAL_STORAGE=true` and `USE_COGNITO=false` to run fully offline with
local JSON storage. No AWS account is needed for local development.

5. Run the backend from the `warmrelay/` folder:

```bash
python backend/run.py
```

The API is available at `http://localhost:5000/api`. Flask also serves the
frontend on the same origin: open **http://localhost:5000/** (use that URL,
not `file://`, because the frontend calls `/api` on its own origin).

### Local accounts & sessions

Registration is open for any role (donor, NGO, volunteer). Passwords are hashed
with Werkzeug and verified on sign-in (minimum 6 characters locally, 8 in
production with Cognito). Google accounts
have no password and must use **Continue with Google**. Sessions are restored on
page refresh via `GET /api/auth/me`; an expired/invalid token signs the user out
cleanly. Nothing is seeded: signing up, signing in with Google, or loading the
app never creates fake donations, requests or profile details.

### Profile & privacy

Every user has an editable profile (nav **Profile** link or click your name).
**Mobile number, address, city, pincode and organisation are all optional** —
donors who prefer not to share personal details can leave them blank and add,
edit or clear them at any time.

- Manual sign-up accepts optional phone/address/city on the form.
- Google sign-up stores only what Google returns (name, email) plus anything the
  user explicitly typed — no placeholder city, phone or address is invented.
- Update via `PUT`/`PATCH /api/auth/profile` with the session token:
  `{"name", "phone", "address", "city", "pincode", "organization"}`. Empty
  strings clear a field; email and role cannot be changed here. Invalid phone
  (not 7–15 digits with optional `+country code`) or pincode (not 6 digits) is
  rejected while blank is always allowed.
- The signup, donate, request and profile forms validate input, disable submit
  buttons while requests are in flight, and show clear error messages with HTTP
  status codes.

### Continue with Google
Both the Sign in and Sign up pages have a **Continue with Google** button.

- **Local dev (offline demo)**: with `GOOGLE_CLIENT_ID` empty and
  `GOOGLE_DEMO_MODE=true`, clicking the button opens a Google-style account
  chooser with two sample accounts plus a "use another account" form. The form
  asks **I am joining as** (donor / NGO / shelter / volunteer); the chosen
  role is stored on the WarmRelay user. Choosing
  an account creates (or signs into) a WarmRelay user with `auth_provider`
  `google_demo` — no Google Cloud project or internet needed.
  When continuing from the Sign up form, the role, city and optional profile
  fields already typed there are carried over and used.
- **Real Google accounts**: create an OAuth 2.0 **Web application** client in
  Google Cloud Console, add `http://localhost:5000` to the authorised redirect
  URIs, then set in `.env`:
  ```env
  GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
  GOOGLE_CLIENT_SECRET=your-client-secret
  GOOGLE_DEMO_MODE=false
  ```
  Restart the server. The button now redirects to Google's OAuth consent screen,
  receives a signed ID token (`id_token`) on the redirect, and the backend
  verifies it (RS256 signature against Google's JWKS, audience, issuer, expiry,
  `email_verified`, nonce/state) at `POST /api/auth/google` before creating or
  linking the WarmRelay account. Demo mode is automatically disabled whenever
  `GOOGLE_CLIENT_ID` is set.

API summary:
- `POST /api/auth/register` → `{name, email, password, role, city?, phone?, address?}`
- `POST /api/auth/login` → `{email, password}` (returns 401 with a clear message on wrong password)
- `GET  /api/auth/providers` → `{"google": {"enabled": bool, "client_id": "...", "demo": bool}}`
- `POST /api/auth/google` → `{credential, nonce?, phone?, address?, city?}` (real ID token) or
  `{demo: true, email, name?, role?, city?}` (local demo only)
- `GET  /api/auth/me` → current user for session restore (Bearer token)
- `PUT|PATCH /api/auth/profile` → update name and optional profile fields (Bearer token)
- `POST /api/auth/logout` → revoke local session token

## Deploy to AWS (production)

The SAM template (`infrastructure/template.yaml`) provisions one stack:

- **CloudFront + S3**: private bucket for the static frontend, served over HTTPS.
  CloudFront also proxies `/api/*` to API Gateway, so the app stays single-origin.
- **API Gateway (REST, stage `prod`) -> Lambda**: one Python 3.12 function runs
  the Flask app through `serverless-wsgi` (`backend/handler.py`).
- **DynamoDB**: on-demand tables for users, donations, requests, allocations,
  deliveries (plus a notifications table reserved for future use).
- **Cognito**: user pool + app client for email/password sign-in and ID tokens.
- **S3 images bucket**, **SNS topic**, and CloudWatch logs via the Lambda role.

### Prerequisites

- AWS account with credentials configured (`aws configure`)
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
- Python 3.12 (SAM builds `backend/requirements.txt` into the Lambda package)

### Deploy

Run from the `warmrelay/` repository root:

```bash
# 1. Build the Lambda package (installs backend/requirements.txt into .aws-sam/build)
sam build --template-file infrastructure/template.yaml

# 2. Deploy the stack (interactive first time)
sam deploy --guided
```

Do **not** pass `--template-file` to `sam deploy`: it would package the raw
`backend/` folder instead of the built artifact (missing Flask/serverless-wsgi
dependencies). Without it, `sam deploy` automatically uses the built template
at `.aws-sam/build/template.yaml`. The first deploy writes `samconfig.toml`
(git-ignored, because guided deploy can save parameter values such as
`AppSecretKey`); subsequent deploys only need `sam build ...` followed by
`sam deploy`.

Suggested first-deploy answers: stack name `warmrelay`, region `ap-south-1`.
Parameters:

| Parameter | Purpose |
|-----------|---------|
| `TablePrefix` | Prefix for DynamoDB tables / resource names (default `warmrelay-prod`). |
| `AppSecretKey` | Long random value for Flask (`python -c "import secrets; print(secrets.token_hex(32))"`). NoEcho; never commit it. |
| `GoogleClientId` | Optional Google OAuth 2.0 Web Client ID. Leave empty to disable Google sign-in (email/password still works). |
| `AllowedOrigins` | Leave empty for the bundled same-origin CloudFront site. Only fill in if you host the frontend on another domain. |

After the stack is created, upload the frontend and invalidate the CDN cache
(use the stack outputs for the bucket and distribution IDs):

```bash
aws s3 sync frontend/ s3://<FrontendBucketName>/ --delete
aws cloudfront create-invalidation --distribution-id <CloudFrontDistributionId> --paths "/*"
```

Open `FrontendUrl` from the stack outputs (HTTPS). Check `ApiHealthCheck`.

### Enable Google sign-in in production (optional)

1. Deploy once and copy the `GoogleOAuthRedirectUri` output
   (`https://<distribution-domain>/`).
2. In Google Cloud Console create an OAuth 2.0 **Web application** client and add
   that URL to **Authorised redirect URIs**.
3. Update the stack with the client ID (no `--template-file`, so the built
   artifact from `sam build` is used):
   `sam deploy --parameter-overrides GoogleClientId=<your-id>.apps.googleusercontent.com`
   Include any other overrides you used on the first deploy (for example
   `AppSecretKey=...`), because `--parameter-overrides` replaces the saved
   values, or rerun `sam build --template-file infrastructure/template.yaml`
   followed by `sam deploy --guided`.
4. Invalidate CloudFront again if you changed any frontend files.

Production notes:
- Passwords live only in Cognito; the backend stores Cognito `sub` IDs, never passwords or hashes.
- Sessions are Cognito **ID tokens** verified against the pool JWKS; local signed tokens are disabled (`USE_COGNITO=true`). Cognito ID tokens expire after 1 hour by default, and the frontend does not refresh them yet, so production users sign in again after the token expires.
- `FLASK_DEBUG=false`, local JSON storage off, weak/blank `SECRET_KEY` is replaced with an ephemeral random key, and only `backend/` (no `.env`, `local_data/` or tests) is packaged for Lambda.
- Frontend assets are versioned with `?v=N` in `index.html`; bump it when changing CSS/JS and run the CloudFront invalidation above.
- Before a large public launch, add API rate limiting / AWS WAF, enable Cognito threat protection, and consider automated backups. Donation image upload UI is not part of the current build (the S3 bucket and client are provisioned).

## Key features (walkthrough)

1. **Register** as a donor, NGO or volunteer — or use **Continue with Google**
   (the Google flow asks which role the user is joining as).
2. **Donate**: Add blankets/jackets/food (or any custom item via **Other**)
   with quantity and location (type an address or use **Use my current
   location**). Every donation records the donor's name.
3. **Request**: An NGO submits an urgent request (e.g. 50 blankets, critical).
   The NGO who sent a request can delete it or mark it completed from the
   request list.
4. **Match**: Open the donation → "Find matches" to see the intelligent allocation
   engine rank requests by urgency, distance and fair distribution.
5. **Allocate**: Allocate part/all of the donation to a request — the donation
   is atomically marked reserved (no double-claiming).
6. **Deliver**: A volunteer claims the delivery, picks it up, and confirms
   delivery with a unique code.
7. **Dashboard**: View blankets delivered, requests fulfilled, pending
   deliveries and urgent unmet needs.
8. **Verify**: Anyone can check a delivery code at `/deliveries/verify/<code>`.

## AWS services demonstrated

- **API Gateway**: REST API (stage `prod`) entry point for all `/api/*` frontend calls.
- **Lambda**: One Python 3.12 function (serverless-wsgi -> Flask) serves every backend route.
- **DynamoDB**: Persistent storage for users, donations, requests, allocations and deliveries. Conditional writes prevent duplicate claims. A notifications table is provisioned for future use.
- **Cognito**: User registration, login and JWT ID tokens (production).
- **S3**: Private bucket for donation images (client provisioned; upload UI not enabled yet).
- **SNS**: Delivery-assigned and delivery-confirmed notifications.
- **CloudFront**: HTTPS hosting for the frontend and same-origin `/api/*` proxy.
- **CloudWatch**: Lambda logs and error monitoring.

## Testing

```bash
pytest tests -q
```

Tests run fully offline against temporary local storage. They cover signup
validation, password hashing, login, signed sessions and logout, optional
profile add/change/clear, Google flows without invented fields, request
ownership, donor names, matching scores, malformed JSON/number handling,
DynamoDB number conversion, read-only AWS-mode startup safety and local
reservation arithmetic.

With the local server running on `http://127.0.0.1:5000`, `python test_e2e.py`
walks through register → donate → request → recommend → allocate → claim →
pickup → deliver → verify → dashboard. Point it at another server with
`WARMRELAY_BASE_URL`. It creates records, so run it against a throwaway
`LOCAL_DATA_DIR` (for example `LOCAL_DATA_DIR=/tmp/warmrelay-e2e python backend/run.py`)
rather than your real `local_data/` folder.

## Project notes

- Submission deliverables: public GitHub repo, ≤3 minute YouTube demo,
  written project write-up.
- No real NGO partnerships or actual deliveries are claimed. The app starts with
  empty data and no seeded or fictional records — every donation, request and
  delivery shown is created live through the app.
- AI coding tools were used to accelerate development and are disclosed in the
  submission write-up.

## License

MIT — build something warm.