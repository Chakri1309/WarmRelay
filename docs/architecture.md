# WarmRelay architecture

## How a request flows (deployed setup)

```text
Browser (frontend: S3 static website or Amplify Hosting)
    |
    |  HTTPS (Amplify) / HTTP (S3 website)  +  API calls to API Gateway
    v
Amazon API Gateway (REST, prod)
    |
    v
AWS Lambda (one Python 3.12 function: serverless-wsgi -> Flask)
    |
    +--> Amazon Cognito    (sign-up/login, OTP verification, password reset, ID tokens)
    +--> Amazon DynamoDB   (users, donations, requests, allocations, deliveries)
    +--> Amazon S3         (donation images bucket)
    +--> Amazon SNS        (delivery notifications)
    +--> Amazon CloudWatch (Lambda logs)
```

The active SAM template (`infrastructure/template.yaml`) deploys this without CloudFront. The frontend is static and calls the API using the base URL in `frontend/config.js`.

There is also a CloudFront variant saved as `infrastructure/template-cloudfront.yaml` (same-origin `/api/*` proxy). That's useful once CloudFront is available on the account.

## Local development

Locally the same Flask app runs on `http://localhost:5000`, serves the frontend, and stores data as JSON files in `local_data/` (git-ignored). No AWS account is needed.

Set `USE_LOCAL_STORAGE=true` and `USE_COGNITO=false` in `.env`.

## Storage layer

The app talks to repository interfaces, not directly to DynamoDB. That keeps the business logic the same in both modes:

- **Local**: JSON file tables
- **AWS**: DynamoDB tables (with Decimal/float handling in the DynamoDB wrapper)

## Preventing double claims

When a donation is reserved, the DynamoDB update uses a condition like:

```text
status = available AND quantity_available >= requested_quantity
```

If two volunteers try to claim the same stock at the same time, only one conditional write succeeds. The local JSON repository follows the same rule.

## Matching logic

For a donation, the matching service scores open requests based on:

- urgency (critical/high/medium/low)
- distance (closer is better)
- how much of the request is still unmet
- a small fairness boost for underserved requests

The result is a ranked list with reasons, so the "why this match" part is visible.

## Auth

- **Production**: Cognito handles passwords and email codes. The backend verifies Cognito ID tokens (JWKS). Signup uses OTP confirmation; password reset uses a Cognito email code.
- **Local**: passwords are hashed with Werkzeug and the app issues signed local session tokens.
- Google sign-in is verified on the backend using Google's JWKS.

## Notes

- Secrets go in `.env` / SAM parameters, not in git.
- The S3 images bucket is provisioned, but image upload UI is not wired into the main flow yet.
- For production hardening: tighten CORS to the real frontend origin, add WAF/rate limiting, and enable Cognito threat protection.
