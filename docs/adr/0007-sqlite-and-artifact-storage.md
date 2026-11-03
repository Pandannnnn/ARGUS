---
status: accepted
---

# Use owned SQLite stores and file-backed artifacts

Use backend-owned SQLite with schema migrations for central application state, and independent durable SQLite storage for each executor's execution journal and observation buffer. UAV processes do not open the central database directly. Keep images, model weights and large recordings outside tracked source; database records retain managed artifact references, checksums and provenance.

This minimizes local operations while preserving mission and observation relationships. Spatial memory initially needs evidence, poses, revisions and associations rather than a vector database. Revisit PostgreSQL if measured write contention or deployment requirements justify the migration cost; a future migration is a deliberate change, not an assumed free switch.

Source: [Q26 and Q33–Q34](../decisions/grilling-record.md).
