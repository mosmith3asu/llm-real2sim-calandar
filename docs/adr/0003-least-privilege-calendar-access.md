# 0003: Least-privilege Google Calendar access and ownership tagging

- Status: accepted
- Date: 2026-12-07

## Context
Users will run this against their personal Google accounts. A bug must not be able to damage
calendars or events the user created by hand.

## Decision
- Default OAuth scope is `calendar.app.created`; the app creates a dedicated calendar and can't
  access any other. `calendar.events.owned` is an explicit opt-in.
- Every event the app writes carries `extendedProperties.private.wbcal = "1"` and a stable
  `wbcal_key`. Updates and deletes are only ever issued for tagged events.
- Each user creates their own OAuth client, so no shared client secret is distributed.

## Consequences
- Setup has one more step (creating a Cloud project), mitigated by `wbcal init` and the setup
  guide.
- Users who want events in their main calendar must opt into a broader scope.
