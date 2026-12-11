# Login and registration

In accordance with the user's requirement to add a page for login and registration, the login form that was originally embedded in the running bullet window is changed to a stand-alone page, with access to a genuine self-help registration.

## Access and Permissions

- Login: `http://127.0.0.1:8000/#/login`
- Registered at `http://127.0.0.1:8000/#/register`
- Initialization of the first administrator: `http://127.0.0.1:8000/#/setup`
- Visitor workspace: `http://127.0.0.1:8000/#/workspace/overview`

The login page enters the unlogged root address, which can change language, go to registration or select a visitor to browse. A session visit root enters the desk. Saves the local destination when a working page goes to login and returns to the original page when it is successful; exits the login page and does not cancel the server.

When there is no account number, the page clearly shows the first initialization entrance, and only the process creates the first administrator. The normal registration is fixed to the viewer and automatically log in, and does not allow the permission to submit role/is_staff/is_suberuser. The administrator continues to allocate operator/viewer privileges for " running and account numbers and privileges ", with the last valid administrator protecting the same. The account page does not create a test administrator or an internal password.

## Pages and Interactives

The page uses the centered authentication area: the Dark Blue Sidebar retains a short module and environment description, and the light-colored high-comparison table highlights the input and submission. Cell phone version focus form. The login is the main entry point and the viewer is registered as a secondary link; The two portals were no longer used as equal rights labels and broad banners and decorations were removed. The input label is always visible and supports password display/hidden, password confirmation, Caps Lock hint, submission waiting, field error and keyboard submission. The account numbers help to indicate the contact administrator's reconciliation or replacement once they are expanded; There is no access to the mailbox authentication code, third-party login or mail retrieval interface.

The form is only entered when the memory memory of the component is maintained, and sensitive fields are cleared when the page exits or switches; the proof is not written in URLs or localStorage. Language preferences are still stored on this machine. Limit submission of duplicates during the request, and the late response does not bring the user who has left back to the authentication page. Connection errors and CSRF failures provide a reminder that can be restored and not automatically reissued.

## Backend engagement

Add `POST /api/ops/register/` Only in the text. `{username,password}` Success. 201 Return existing session structure and login; not initialized return 409 `setup_required`, login back 409 `already_authenticated`. General registration does not have parameters for drawing rights.

Validation returned 400 `validation_error` and `field_errors`. The frontend translates user name repetition, length, character limitation, common/pure number/similar password error into a Chinese/Russian hint. The user name goes to the end blank and Unicode regularizes, adding a new account number that ignores case-checking renames; no renames old account numbers.

Register through the AccountGuard serial check name and restricted budget, rolling back when account numbers/groups/audits fail; single address highest 15 min 5 It's a second attempt to register. 429 Returns the number of seconds to wait. Add `RegistrationAttempt` Tables, separate from original log-in limit streams. Existing CSRFs, session rotations, account privileges and audits continue to take effect.

## Validation and existing records

All backends of the current cycle 126 Test passed (original) 112 + Add 14 The first-end contract, authentication navigation, task/challenge competition, real login registration process and trilingual screen are performed by a single runner in the new test library. The test user name exists only in the isolation library and the actual platform account is created by the user.

Final authentic authentication check 55 Item adopted, original workflow 24 Item, Task Operations 5 Item, page break history 12 Item, operator interface 49 Entries pass; Type check and Production build pass. Task competition checks extend to 16 Item: When the completion results are opened at the same time as the response is received from the backstage, the same result is not repeated and the reset and the event selection is reset; the active re-opening results remain valid. The main service also performs a read-only check, original 21 The full fingerprints of the experiment remained unchanged and no test account number was created for the main library.

SHA256 Checklist for the current round (local project archive). The previous delivery package is the pre-registration version, the old package and the old authentication reservation, which do not use their fingerprints to claim to cover the current round change. The current source/construction and uniform check of the income port is the latest version.

## Open Source Reference and Account Experience Modification

The user then requested that the authentication portal be re-judged from a project perspective and that the account interface be improved using the open source system. The login is of practical use to the current assignment attribution, operational authority and audit; Self-service registration is an access strategy and is not a function that must be provided by the factory system. Grafana's registration configuration, Keyclak's optional registration and ThingsBoard's role/resource allocation provide a reference for this. Deployment to future plants should be based on the management of the field personnel to determine the scope of the unified account opening, SSO, self-help registration and anonymous visits; The current version continues to maintain the registration of local viewers and visitors to the site, with no claims that organizational clearance or factory identity access has been achieved.

The layout refers to the focus sheet for shadowcn, the main operation of Tabler, and the search and line operation layers of the carbon datasheet. This is done in the existing Vue component, using only structural principles, without copying third-party brands, pictures or complete source codes and without introducing a new UI framework. See official source. References (local project archive).

The account area after login separates the personal identity, current capability and administrator's account directory. The full role description can be expanded; the new account number is expanded as needed to support the structured field error. The administrator can search, filter the account number on a status basis, and the role change is retained as a draft before it is clearly saved; the decommissioning has a confirmation step. The actual authorization of the account number and data remains determined by the original backend.

Pre- and post-reform current cycle screens, step-by-step reviews, final browser regressions and source-code fingerprints Account experience adaptation validation (local project archive). The above-mentioned auth validation list is historical evidence at the time of first realization; this visual and interactive adaptation is based on the new list.
