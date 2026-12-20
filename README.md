# WarmRelay

WarmRelay is a web app for coordinating winter donations in Hyderabad. It connects people who want to donate winter essentials with NGOs/shelters that need them, and volunteers who can handle pickup and delivery.

The goal is simple: make sure useful donations actually reach the right place, instead of getting stuck because of poor coordination.

**Live app:** https://staging.d3u9lz92zy0wtm.amplifyapp.com

## Why this project is needed

During winter drives, the problem is usually not a lack of willingness to help. The real problems are coordination and visibility:

- Donors have blankets, jackets, food, or other essentials, but don't know which nearby shelter needs them right now.
- NGOs/shelters may urgently need specific items, but requests are scattered across calls, messages, and spreadsheets.
- Volunteers often don't have a clear pickup/delivery flow, which causes delays or duplicate effort.
- The same donation can get promised twice, or there is no clear confirmation that supplies were actually delivered.

WarmRelay brings these three roles into one flow. It helps people post real needs, match donations to the most relevant requests, and track delivery until handoff is confirmed.

## What the app covers (features)

### 1. Accounts and roles
- Sign up as **Donor**, **NGO/Shelter**, or **Volunteer**.
- Email + password login.
- **Continue with Google** sign-in.
- Email OTP verification during signup (production/Cognito flow).
- Forgot password / reset password using an email code.
- Session restore (`/api/auth/me`) so users stay signed in after refresh (until token expiry).
- Profile page where users can view and update their details (name, phone, address, city, pincode, organization). Optional fields can be added, edited, or cleared.

### 2. Donor flow
- Create a donation with item type (blankets, jackets, sweaters, caps, socks, food, or a custom item), quantity, and location.
- Use typed address or current location.
- View donation listings and donation status.
- Find matching NGO requests for a donation.
- Allocate part or all of a donation to a selected request.

### 3. NGO/Shelter flow
- Create a request for needed items with quantity, urgency, and location.
- View open requests and their status.
- Delete/complete requests they own (based on app rules).
- Receive matched donations through the allocation flow.

### 4. Smart matching (allocation engine)
- Ranks open requests for a donation instead of picking randomly.
- Scoring considers:
  - **Urgency** (critical/high/medium/low)
  - **Distance** between donor and request
  - **Quantity fit / remaining need**
  - **Fair distribution boost** so underserved requests are not ignored
- Returns an explainable ranked list (why a request is a good match).

### 5. Allocation and duplicate-claim protection
- Donations can be reserved/allocated to requests.
- Uses atomic conditional updates (DynamoDB condition expression; same rule enforced in local mode) so the same available stock cannot be double-claimed by two users at the same time.

### 6. Volunteer delivery flow
- Volunteers can see/claim deliveries.
- Delivery status flow: claimed → picked up → delivered.
- Delivery confirmation uses a **unique delivery code**.
- Anyone can verify a delivery code through the verification endpoint/UI flow.

### 7. Dashboard and visibility
- Dashboard shows key counts like items delivered, requests fulfilled, pending deliveries, and urgent unmet needs.
- Helps track what is actually moving, not just what was promised.

### 8. Notifications
- Notification service is wired for delivery-related events (e.g., delivery assigned/confirmed) through SNS in AWS mode.
- Local mode logs notification events for development.

### 9. Local development mode (no AWS required)
- Runs fully offline with JSON file storage in `local_data/`.
- Uses local signed session tokens for auth in local mode.
- No seeded/fake records are created by the app.

## AWS services used (and why)

This project uses AWS services for a real serverless deployment:

| AWS service | How WarmRelay uses it | Why it is needed |
|---|---|---|
| **Amazon API Gateway** | Exposes the REST API (`/prod/api/...`) that the frontend calls. | Gives a managed HTTP entry point for the backend. |
| **AWS Lambda** | Runs the Flask backend (`serverless-wsgi` handler) without managing servers. | Serverless compute that scales on demand and fits the project’s event/request model. |
| **Amazon DynamoDB** | Stores users, donations, requests, allocations, and deliveries. | Fast NoSQL storage; conditional writes prevent duplicate donation claims. |
| **Amazon Cognito** | Handles user pool auth, email OTP verification, password reset, and ID tokens in production. | Secure managed authentication instead of custom password/token infrastructure in prod. |
| **Amazon S3** | Hosts static frontend files (S3 website hosting in active template) and provides an images bucket for donation images. | Simple static hosting/storage; image bucket is ready for future upload UI. |
| **Amazon SNS** | Sends/handles delivery notification messages. | Decouples notification delivery from the main app flow. |
| **Amazon CloudWatch** | Captures Lambda logs/errors. | Debugging and monitoring in production. |
| **AWS Amplify Hosting** | Hosts the live frontend over HTTPS. | Gives an easy HTTPS frontend URL for the deployed app (important for Google sign-in). |
| **AWS SAM** | Defines and deploys infrastructure as code (`infrastructure/template.yaml`). | Repeatable deployment and clear resource definitions. |

### Deployment shape (current)

- Frontend: Amplify Hosting (HTTPS) — `https://staging.d3u9lz92zy0wtm.amplifyapp.com`
- Backend: API Gateway + Lambda
- Data/Auth: DynamoDB + Cognito
- Frontend-to-API connection: `frontend/config.js` sets `window.WARMRELAY_API_BASE` to the deployed API URL.

The active SAM template is `infrastructure/template.yaml` (S3 static website + API Gateway + Lambda, no CloudFront).  
A CloudFront same-origin variant is kept at `infrastructure/template-cloudfront.yaml` for later use.

## Tech stack

- **Backend:** Python 3.12, Flask
- **Frontend:** HTML, CSS, JavaScript
- **Maps:** Leaflet + OpenStreetMap
- **Local storage:** JSON files (`local_data/`, git-ignored)
- **AWS:** SAM, Lambda, API Gateway, DynamoDB, Cognito, S3, SNS, CloudWatch, Amplify

## Project structure

```text
warmrelay/
  backend/
    run.py                  # local dev entry point
    handler.py              # AWS Lambda entry point
    app/
      routes/               # auth, donations, requests, allocations, deliveries
      services/             # matching, allocation, notifications
      repositories/         # local/DynamoDB repository implementations
      infrastructure/       # Cognito, DynamoDB, S3, SNS, Google auth
      models/               # data models
  frontend/
    index.html
    css/style.css
    js/api.js               # API calls
    js/app.js               # UI/app logic
    config.js               # deployed API base URL
  infrastructure/
    template.yaml           # active SAM template
    template-cloudfront.yaml
  tests/
  docs/architecture.md
  .env.example
```

## Run locally

### Prerequisites
- Python 3.12+

### Setup

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# macOS/Linux
source venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # macOS/Linux
```

Set these in `.env` for local mode:

```env
USE_LOCAL_STORAGE=true
USE_COGNITO=false
```

Run:

```bash
python backend/run.py
```

Open: `http://localhost:5000/`

> Use `localhost:5000` (not `file://`) because the frontend calls the API on the same origin.

## Google sign-in setup

- **Local demo mode:** if `GOOGLE_CLIENT_ID` is empty and `GOOGLE_DEMO_MODE=true`, the app shows a local demo Google chooser.
- **Real Google sign-in:** create a Google OAuth 2.0 Web Client ID and add your frontend origin/redirect URL (for the live app, use the Amplify URL). Then set:

```env
GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
GOOGLE_DEMO_MODE=false
```

For AWS deployment, pass the same value as `GoogleClientId`.

## Deploy to AWS (SAM)

### Prerequisites
- AWS CLI configured
- AWS SAM CLI
- Python 3.12

### Build and deploy

```bash
sam build --template-file infrastructure/template.yaml
sam deploy --guided
```

Suggested settings:
- Stack name: `warmrelay`
- Region: `ap-south-1` (or your choice)

Main parameters:

| Parameter | Purpose |
|---|---|
| `TablePrefix` | Prefix for DynamoDB tables/resources |
| `AppSecretKey` | Random Flask secret (`python -c "import secrets; print(secrets.token_hex(32))"`) |
| `GoogleClientId` | Google OAuth Web Client ID (optional) |
| `AllowedOrigins` | CORS allowed origins (`*` for quick start; tighten later) |

After deploy:
1. Copy `ApiBaseUrl` from stack outputs into `frontend/config.js`.
2. Upload frontend to the S3 website bucket (or deploy `frontend/` to Amplify for HTTPS).
3. If using Google sign-in, add the live frontend URL in Google Cloud Console.

## API overview

### Auth
- `POST /api/auth/register`
- `POST /api/auth/confirm-signup`
- `POST /api/auth/resend-confirmation`
- `POST /api/auth/login`
- `POST /api/auth/forgot-password`
- `POST /api/auth/reset-password`
- `POST /api/auth/google`
- `GET /api/auth/me`
- `PUT/PATCH /api/auth/profile`
- `POST /api/auth/logout`

### Core app
- `GET/POST /api/donations`
- `GET/POST /api/requests`
- `POST /api/allocations/recommend`
- `POST /api/allocations/allocate`
- `POST /api/deliveries/claim`
- `POST /api/deliveries/pickup`
- `POST /api/deliveries/deliver`
- `GET /api/deliveries/verify/<code>`
- `GET /api/health`

## Tests

```bash
pytest tests -q
```

Tests run locally with temporary storage (no AWS required).  
`test_e2e.py` can run an end-to-end API walkthrough against a running local server.

## Notes

- `.env`, `samconfig.toml`, `local_data/`, `.aws-sam/`, and virtualenv folders are ignored and should not be committed.
- If AWS keys were ever exposed, rotate/delete them in IAM.
- Donation image upload UI is not fully wired yet, but the S3/image infrastructure is in place.

## License

MIT
