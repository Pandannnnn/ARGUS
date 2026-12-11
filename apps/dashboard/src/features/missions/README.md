# missions

Operator review and supervision (M1-UI01):

- `MissionPage`: evidence, route sketch (with the pattern's landmark or corridor), survey pattern, limits, route generator and hash, readiness, the sightings its drone captured in flight (`SightingsPanel`, UI-SGT01), history and the review actions (approve, modify, defer, reopen, reject, dispatch).
- `ActiveFlight`: the live flight card with abort and resolve.
- `ManualMissionPage`: an operator-written mission for review.
- `MissionFields`: the editable mission fields shared by Modify and the manual form.
- `SurveyFields`: the survey pattern picker in `MissionFields` (MIS-PAT02). It offers only the zone's permitted patterns, landmarks and corridors from `GET /zones`, with settings bounded by the catalog and starting at its defaults. Modify keeps the revision's pattern unless the operator chooses another; a backend refusal is shown beside the setting it names.
- `survey.ts`: how a survey pattern is described, its draft and request, the catalog defaults, and which field a refusal names (MIS-PAT01, MIS-PAT02).

Every action calls the backend contract; the backend decides permissions.
