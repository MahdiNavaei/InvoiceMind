# Dibiran Frontend

Next.js App Router UI for `Dibiran` with bilingual UX (English / فارسی), run operations, quarantine workflows, and governance visibility.

## Development

```bash
npm ci
npm run dev
```

## Quality

```bash
npm run typecheck
npm run test
npm run build
```

## Environment

Copy sample env:

```bash
cp .env.local.example .env.local
```

PowerShell alternative:

```powershell
Copy-Item .env.local.example .env.local
```

Required variable:
- `INVOICEMIND_API_BASE_URL`

Use the login form with a backend-created user. Do not put credentials in the frontend environment.

## Main routes

- `/[lang]/dashboard`
- `/[lang]/upload`
- `/[lang]/runs`
- `/[lang]/runs/[runId]`
- `/[lang]/runs/[runId]/compare/[otherRunId]`
- `/[lang]/quarantine`
- `/[lang]/governance`
- `/[lang]/settings`

For full project overview, see root `README.md`.
