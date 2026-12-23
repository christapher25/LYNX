# Data safety form (draft answers from the code)

Google's words ([Data safety](https://support.google.com/googleplay/android-developer/answer/10787469), read 2026-12-22): "Collect" is sending
data from the app off the device. Data processed only in memory for the request need not be disclosed, but use beyond that, **including
logging, must be declared**. The form must be completed even by apps that collect nothing.

## What the app sends and keeps
| Data | Where | Code |
|---|---|---|
| Access token | sent as a header on each request; kept in the phone's secure storage, this device only | mobile/lib/client.ts:24, mobile/lib/session.ts:72, mobile/lib/secureStore.ts:7 |
| API address | typed by the user, kept with the token; https only (plain http only to the same computer, development builds) | mobile/lib/address.ts:25 |
| Permissions | internet only; no backup | mobile/app.json:11-12 |
| Analytics, ads, crash reports, contacts, location, files | none: no such package or code | mobile/package.json |

## What the server receives and keeps
| Data | Kept how long | Code |
|---|---|---|
| IP address | rate-limit counter, about one minute | api/main.py:205, api/ratelimit.py:113 |
| IP address, method, path | server access log, until deleted (no setting turns it off today) | api/server.py:14 |
| Method, path, status | application log | api/main.py:216 |
| Token | only its hash (rate limit, sign-in) | api/ratelimit.py:76 |
| Email, device name, payment reference (accounts only; encrypted) | 30 days after deletion; payment reference for the accounting period | api/privacy/register.py:16, docs/security/PERSONAL_DATA.md |
| Passkey public key, sessions, consent and account events | until account deletion; events are kept | api/privacy/userstore.py:87-180 |

The app today signs in with a token only: it creates no account and asks for no email.

## Proposed answers
| Question | Proposed | Note |
|---|---|---|
| Does the app collect or share user data? | **Collects: yes** | the IP address reaches logs; the token identifies a user |
| Data types | "Device or other IDs" or the closest type for IP address; "User IDs" if tokens are issued per person | **OWNER / GUIDE TO CONFIRM** which type Google expects for IP addresses |
| Purpose | app functionality; fraud prevention, security | |
| Shared with third parties? | No | true only while the host is a service provider under contract. **OWNER / GUIDE TO CONFIRM** |
| Encrypted in transit? | Yes, **only once the server is https** | not deployed yet |
| Can users ask for deletion? | **Cannot say yes today** | no route, command or contact exists (README item 1) |

If accounts are ever offered from the app (passkeys), add: email address, name of the device, purchase history; and Google then requires
deletion inside the app **and** at a web address
([account deletion](https://support.google.com/googleplay/android-developer/answer/13327111), read 2026-12-22).

Before submitting: the form must agree with the privacy policy, and both with what the deployed server really logs.
