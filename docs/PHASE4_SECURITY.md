# Phase 4 security

## Controls

| Risk | Control | Test |
|---|---|---|
| A change you did not want | Level per service; every write asks on screen and sends what was shown. Voice, mail or page text cannot approve | `test_connectors.py`, `test_integrations.py` |
| Token sent elsewhere | HTTPS only, the account's own hosts only, no redirects | `test_integrations.py` |
| Token read from disk or by the assistant | Windows DPAPI encryption; the file tools refuse the sign-in and saved-run files | `test_phase4_security.py` |
| Token in logs or errors | Errors are redacted; the service log holds no contents | `test_integrations.py` |
| Sign-in interception | PKCE, loopback listener, state check | `test_integrations.py` |
| A change sent twice | Writes are never retried after they may have arrived; resume skips them | `test_workflow_recovery.py` |
| Expired or revoked access | One refresh, then "connect again" | `test_integrations.py` |
| Private data leaving through a search | Plans that put it in a web search or research are refused | `test_phase4_security.py` |
| Deletion that cannot be undone | No permanent delete of mail or files, no merge, no purchase. Deleting a calendar event asks first | `test_connectors.py` |
| A test reaching a real account | Requests to connector hosts fail unless stood in | `tests/conftest.py` |

## What this does not cover

- Mail, messages and documents are marked as outside data for the model. That lowers the risk of
  instructions hidden in them and cannot rule it out. The question on screen does not depend on it.
- The web-search rule applies to plans and workflows. In a live conversation the model calls tools
  one at a time, and only the marking above stands between private text and a search query.
- What you read from a service is sent to your AI provider when it answers or summarizes.
- DPAPI protects against other Windows accounts and copied files, not against programs running as
  you. Off Windows the sign-in file is only restricted to your user, not encrypted.
- Access levels are enforced by this app. A pasted token keeps whatever rights you gave it, and
  GitHub's code sign-in grants `repo` even for Read only.
- Connectors have not been exercised against live services.
