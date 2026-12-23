# Account live tests

Each group runs against its own isolated instance (`tests/stack/README.md`), so groups can run in parallel.
Requirements: those of `tests/stack`, and network access to build the browser image of the passkey test.

| Command | Contents | Measured time, instance included |
|---|---|---|
| `tests/live/accounts/run.sh core` | identical responses, lockout, cookies, logout, refresh reuse, one-time codes, passkey in a browser | about 5 min |
| `tests/live/accounts/run.sh recovery` | reset and change of password and email, Remember Me, sign out everywhere, realm settings (`tests/stack/test_realm_*_live.py`) | about 8 min |
| `tests/live/accounts/run.sh passkey` | moderator and admin passkey rules (`tests/stack/test_mfa_live.py`) | about 8 min |
| `tests/live/accounts/run.sh timing` | response times of the login and reset POSTs; not gating | about 3 min |

The `core`, `recovery` and `passkey` groups use the relaxed edge limits and the short refresh interval. The shipped
limits are tested by `tests/stack/test_edge_limits_live.py`, and the refusal of the administration pages by
`tests/edge/test_edge_admin.py`.

## Timing method

Only the credential POST is timed, sequentially, with 200 samples per arm after 20 warm-up requests, in a recorded
random order. The arms are existing accounts, unknown identifiers and a second set of existing accounts. The noise
floor is the 95th percentile of the difference of medians between the two existing sets over 1000 bootstrap resamples;
the tolerance is the larger of three times that and 10 ms. A tolerance above a quarter of the existing-account median
makes the run inconclusive (skipped, with the numbers printed), never passed. The login medians are close to that
boundary, so the group is not part of the gate. `TIMING_OUT=<file>` appends one JSON line per measurement.
