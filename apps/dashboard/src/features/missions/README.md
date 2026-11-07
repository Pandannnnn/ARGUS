# missions

Operator review and supervision (M1-UI01):

- `MissionPage`: evidence, route sketch, limits, readiness, history and the review actions (approve, modify, defer, reopen, reject, dispatch).
- `ActiveFlight`: the live flight card with abort and resolve.
- `ManualMissionPage`: an operator-written mission for review.
- `MissionFields`: the editable mission fields shared by Modify and the manual form.

Every action calls the backend contract; the backend decides permissions.
