# Development roadmap

These items describe planned work. Use synthetic statements and mocked inference responses for regression tests.

## P0 · Protect shared data

- [ ] Define shared and restricted operations. Require administrator permission for account creation and enforce wallet access on the server. Derive the recorder from the session and store the selected owner separately.
- [ ] Require CSRF protection for state changes. Move deletion, logout, automatic recategorization and category color updates off GET routes. Verify that browsing cannot change stored records.
- [ ] Validate file content, request size, PDF page count, image dimensions and processing time before parsing or forwarding uploads. Reject malformed files without changing data.
- [ ] Make shopping-list replacement opt-in and atomic. Preserve the previous list when an image is missing, recognition fails or the result is empty.
- [ ] Require explicit consent for remote inference, minimize transaction text and remove image metadata. Verify that local-only mode makes no inference requests.

## P1 · Reconcile the ledger

- [ ] Fix the final OTP PDF row being appended twice. Test statements with and without closing summaries, multiline entries and missing text layers. Reject empty parses before saving a digest.
- [ ] Preview imports and flag overlapping statement rows. Distinguish legitimate repeated purchases from duplicates. Match both sides of transfers across imports.
- [ ] Compare closing balances at the statement date regardless of row ordering. Require confirmation and an audit record for each adjustment.
- [ ] Store currency and exact amounts. Reject unsupported currencies until conversion rules exist. Test fractional amounts and pending, reversed and declined entries.
- [ ] Separate transfers and balance adjustments from spending. Distinguish opening balance, period movement and closing balance. Apply the same month filter to charts, lists and exports.
- [ ] Bound chart color selection. Verify that more categories than palette colors still render.

## P1 · Harden authentication and output

- [ ] Add a one-time account creation command, login throttling, password policy and explicit session expiry. Configure secure cookies for HTTPS and invalidate stale sessions after credential changes.
- [ ] Validate identifiers, amounts, types, field lengths and colors server-side. Remove dynamic HTML attribute construction and restrict redirects to local destinations.
- [ ] Neutralize spreadsheet formulas in exported text fields. Test punctuation, accented characters and formula-like input.
- [ ] Redact import and inference errors in logs. Provide actionable feedback without exposing statement contents or credentials.

## P2 · Improve reliability and maintainability

- [ ] Fix JSON ID parsing in the experimental suggestion endpoint. Validate suggestions against server-side categories. Test missing credentials, timeouts, echoed prompts and invalid responses with mocks.
- [ ] Preview bulk keyword matches before applying changes. Separate automatic rules from user approvals and support undo.
- [ ] Replace name-based references with foreign keys and migrations. Test renames and deletion of referenced categories. Replace fixed owner choices with database records.
- [ ] Split Flask routes, import parsers and reporting services. Move initialization out of module import. Use database aggregation and pagination.
- [ ] Pin tested dependencies, document optional OCR packages and verify browser asset integrity. Remove stale setup UI and redundant imports.
- [ ] Automate clean-install, authentication, template, import and report tests. Add a secret scan and verify that repository contents exclude runtime data and hosting configuration.
