# Qpilot enterprise dashboard (Gate I)

React + TypeScript surface for blueprint progress and enterprise readiness.

```bash
cd frontend/dashboard
npm ci
npm run build
```

Serve the built files from the Qpilot API at `/dashboard/` (see `backend/server.py`).  
Commit the rebuilt index and its hashed assets together when changing dashboard source. The Studio serves them directly. Hosted identity-provider and multi-tenant release acceptance remain open.
