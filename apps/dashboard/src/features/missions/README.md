# missions

Operator review and supervision (M1-UI01):

- `MissionPage`: evidence, route sketch (with the pattern's landmark or corridor), survey pattern, limits, route generator and hash, readiness, history and the review actions (approve, modify, defer, reopen, reject, dispatch).
- `ActiveFlight`: the live flight card with abort and resolve.
- `ManualMissionPage`: an operator-written mission for review.
- `MissionFields`: the editable mission fields shared by Modify and the manual form. Modify keeps the revision's survey pattern unless the operator chooses the zone's lawnmower.
- `survey.ts`: how a survey pattern is described, and the request that keeps it on Modify (MIS-PAT01).

Every action calls the backend contract; the backend decides permissions.
