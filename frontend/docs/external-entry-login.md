# External-entry login page

`/login` explains how to enter CeCeMate from the external business system. It
contains no password, registration or provider sign-in form and does not fetch
setup status or provider lists.

External provisioning, ticket redemption and `/auth/callback` are unchanged.
This frontend-only change does not disable backend local authentication APIs.
It applies wherever this frontend image is deployed, without nginx changes.

The notice distinguishes failed login (`error`), disabled accounts
(`error=account_disabled` or the server's account context), and missing/expired
sessions (`next`). URL values are never echoed into the page. Unauthenticated
visitors stay on the notice to avoid redirect loops. Authenticated visitors
without a login error resume their validated local `next` destination.

Rebuild the frontend image to deploy. Verify with `pnpm typecheck` and
`pnpm rstest run tests/unit/app/login-account-disabled.dom.test.tsx`.
