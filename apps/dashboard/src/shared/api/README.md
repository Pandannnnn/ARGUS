# API contracts

`openapi.json` is exported from the backend (`scripts/export_openapi.py`) and `schema.d.ts` is generated from it (`npm run gen:api`). Do not edit either by hand; `check:api` and a backend test detect drift. Keep real authentication credentials out of committed client configuration.
