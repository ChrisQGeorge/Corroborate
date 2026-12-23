# Planned-feature tests (strict xfail)

Every row is a test that encodes a documented but unbuilt feature. Each is `@pytest.mark.planned` + `xfail(strict=True, reason="PLANNED: <doc §section> …")`, so:

- today it **xfails** (almost all with `ModuleNotFoundError: app.<module>`: the module is the proposed seam; a few call a documented route that returns 404, or expect a Settings error that is not raised yet);
- the day the feature lands and the test passes, strict xfail turns it red (**XPASS**): remove the marker, and update the test if the design changed.

The module and function names are **proposals made by the tests**, not decisions. When the real design differs, change the test to the real name and keep the behaviour. The docs win over the tests.

Run: `tests/scripts/test.sh` (unit stage; planned tests run as xfail). Show them: `pytest -c tests/api/pytest.ini -m planned -rx tests`. See what they fail on today: add `--runxfail`.

Totals: **135 tests, 278 cases**; 275 api cases run in the unit stage, 3 are edge (`edge` + `planned`, need a live session cookie, skip otherwise).

Not covered by a test here because the repo's test image has no access to them (config, not code): Keycloak realm settings (refresh rotation, features-disabled list), Caddy rules (those are asserted live in `tests/edge/test_edge_headers.py` and `test_edge_spoof.py`), and the `.fga.yaml` model test from design 05 §3 (belongs with the future `authz/` directory).

| File | Test | Cases | Doc citation | Feature encoded |
|---|---|---|---|---|
| `api/planned/test_planned_authz.py` | `test_require_allows_only_on_explicit_check` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: deny by default; every protected action calls OpenFGA Check |
| `api/planned/test_planned_authz.py` | `test_fails_closed_when_openfga_down` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: deny by default, including when OpenFGA is unreachable (fail closed) |
| `api/planned/test_planned_authz.py` | `test_lock_semantics` | 5 | `docs/design/05-authorization-model.md` | §1 note 1: lock rule is one explicit api rule: can_propose AND (not locked OR moderator) |
| `api/planned/test_planned_authz.py` | `test_per_scope_merge_quorum_with_author_excluded` | 1 | `docs/design/05-authorization-model.md` | §1 note 2: 'can review a CR' must hold for EVERY touched scope; merge rule computed in the api, author excluded |
| `api/planned/test_planned_authz.py` | `test_blocked_user_cannot_contribute` | 1 | `docs/design/05-authorization-model.md` | §1: contributor is user:*, a `blocked` tuple removes can_contribute |
| `api/planned/test_planned_authz.py` | `test_scope_owner_sync_is_idempotent` | 1 | `docs/design/05-authorization-model.md` | §2 Tuple lifecycle: scope_owner rows mirror to scope#owner_group tuples, idempotently |
| `api/planned/test_planned_authz.py` | `test_settings_require_openfga_outside_dev` | 2 | `docs/design/04-security-and-threat-model.md` | §3.5: OpenFGA url + preshared key are required outside dev (no defaults) |
| `api/planned/test_planned_authz.py` | `test_client_never_enables_caches_or_batchcheck` | 1 | `docs/design/04-security-and-threat-model.md` | §3.5: Check query cache and iterator cache are OFF; BatchCheck is not used for decisions |
| `api/planned/test_planned_authz.py` | `test_user_cannot_edit_or_close_another_users_change_request` | 1 | `docs/design/05-authorization-model.md` | §1: change_request can_edit is the author; can_close is the author or a moderator |
| `api/planned/test_planned_authz.py` | `test_user_cannot_edit_another_maintainers_fork` | 1 | `docs/design/05-authorization-model.md` | §1: fork can_edit is its maintainer |
| `api/planned/test_planned_authz.py` | `test_object_ids_are_checked_not_trusted` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: the check names the requested object |
| `api/planned/test_planned_authz.py` | `test_new_mutating_route_without_check_is_denied` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: deny by default at the api layer |
| `api/planned/test_planned_authz.py` | `test_route_denies_when_openfga_unreachable` | 1 | `docs/design/04-security-and-threat-model.md` | §3.4: a route whose check cannot reach OpenFGA refuses and writes nothing |
| `api/planned/test_planned_authz.py` | `test_revoked_role_takes_effect_on_next_request` | 1 | `docs/design/04-security-and-threat-model.md` | §3.5: decisions are not cached |
| `api/planned/test_planned_authz.py` | `test_blocked_reviewer_cannot_review` | 3 | `docs/design/05-authorization-model.md` | §1: a blocked account cannot review |
| `api/planned/test_planned_bff_sessions.py` | `test_logout_everywhere_revokes_both_stores` | 1 | `docs/design/04-security-and-threat-model.md` | §3.3: 'log out everywhere' = Keycloak user-session revocation + Valkey purge for that sub |
| `api/planned/test_planned_bff_sessions.py` | `test_logout_everywhere_route_requires_identity` | 1 | `docs/design/04-security-and-threat-model.md` | §3.3: route POST /api/me/logout-everywhere requires an identity and the CSRF gate |
| `api/planned/test_planned_bff_sessions.py` | `test_session_wide_logout_procedure_steps` | 1 | `docs/design/06-operations.md` | §7: session-wide logout = rotate cookie_secret + flush Valkey + revoke Keycloak sessions |
| `api/planned/test_planned_bff_sessions.py` | `test_api_has_no_session_module_surface` | 1 | `docs/adr/0010-bff-sessions.md` | the api never mints, stores or validates tokens/sessions (no custom session code) |
| `api/planned/test_planned_capture.py` | `test_file_upload_refused` | 1 | `docs/adr/0008-capture-dont-upload.md` | contributors submit URLs only; a file upload is refused |
| `api/planned/test_planned_capture.py` | `test_only_http_urls` | 6 | `docs/adr/0008-capture-dont-upload.md` | only public http(s) URLs; no file:, ftp:, data: or offline sources |
| `api/planned/test_planned_change_requests.py` | `test_legal_transitions` | 8 | `docs/design/03-contribution-and-review.md` | §3 CR state machine |
| `api/planned/test_planned_change_requests.py` | `test_terminal_states_have_no_exits` | 2 | `docs/design/03-contribution-and-review.md` | §3 CR state machine (merged/closed are terminal) |
| `api/planned/test_planned_change_requests.py` | `test_no_force_merge_event` | 1 | `docs/design/03-contribution-and-review.md` | §3: there is no force merge; moderators can only close |
| `api/planned/test_planned_change_requests.py` | `test_close_requires_reason` | 1 | `docs/design/03-contribution-and-review.md` | §3: close needs a reason |
| `api/planned/test_planned_change_requests.py` | `test_push_after_approval_dismisses_approvals` | 1 | `docs/design/03-contribution-and-review.md` | §3: a new push after approval resets approvals (stale-review dismissal) |
| `api/planned/test_planned_change_requests.py` | `test_author_cannot_approve` | 1 | `docs/design/03-contribution-and-review.md` | §3: authors cannot approve their own CR |
| `api/planned/test_planned_change_requests.py` | `test_coauthor_cannot_approve` | 1 | `docs/design/03-contribution-and-review.md` | §3: reviewers who co-authored commits in the CR cannot approve it |
| `api/planned/test_planned_change_requests.py` | `test_quorum_requires_every_touched_scope` | 1 | `docs/design/03-contribution-and-review.md` | §5: approval needed from >=1 eligible reviewer of EACH touched owned scope |
| `api/planned/test_planned_change_requests.py` | `test_ownerless_scope_uses_general_pool` | 1 | `docs/design/03-contribution-and-review.md` | §5: ownerless scopes fall back to the general graph-reviewer pool |
| `api/planned/test_planned_change_requests.py` | `test_required_approvals_per_scope` | 1 | `docs/design/03-contribution-and-review.md` | §5: N is 2 for high_traffic or recently locked scopes (default 1) |
| `api/planned/test_planned_change_requests.py` | `test_inference_same_approval_bar_as_evidence` | 1 | `docs/adr/0004-peer-reviewed-change-requests.md` | inferences are reviewed to the same bar as evidence |
| `api/planned/test_planned_change_requests.py` | `test_lock_blocks_non_moderators_and_freezes_open_crs` | 1 | `docs/design/03-contribution-and-review.md` | §8 Locks: locked scopes refuse CRs from non-moderators; open CRs touching them freeze |
| `api/planned/test_planned_change_requests.py` | `test_lock_requires_reason_and_expiry` | 1 | `docs/design/03-contribution-and-review.md` | §8 Locks: reason and expiry are required |
| `api/planned/test_planned_change_requests.py` | `test_big_diff_needs_moderator_ack` | 1 | `docs/design/03-contribution-and-review.md` | §4.5 Validation: >200 changed rows needs a moderator acknowledgement (soft limit) |
| `api/planned/test_planned_change_requests.py` | `test_premise_cycle_rejected` | 1 | `docs/design/03-contribution-and-review.md` | §4.4 Validation: the premise graph must be a DAG |
| `api/planned/test_planned_change_requests.py` | `test_verdict_terms_advise_not_block` | 1 | `docs/design/03-contribution-and-review.md` | §4.6 Validation: verdict-term lint is advisory (reviewer attention), never a block |
| `api/planned/test_planned_change_requests.py` | `test_same_reviewer_approving_twice_concurrently_counts_once` | 1 | `docs/design/03-contribution-and-review.md` | §5: one reviewer counts once under concurrent approval |
| `api/planned/test_planned_change_requests.py` | `test_two_simultaneous_approvals_merge_exactly_once` | 1 | `docs/design/03-contribution-and-review.md` | §3, §5: simultaneous approvals merge exactly once |
| `api/planned/test_planned_change_requests.py` | `test_author_holding_reviewer_or_moderator_role_cannot_approve` | 8 | `docs/design/03-contribution-and-review.md` | §3: a second role does not let an author or proposer approve |
| `api/planned/test_planned_change_requests.py` | `test_locked_scope_refuses_approval_and_merge_by_non_moderator` | 1 | `docs/design/03-contribution-and-review.md` | §8 Locks: no approval or merge by a non-moderator |
| `api/planned/test_planned_data_store.py` | `test_prefixed_ulid_ids` | 9 | `docs/design/01-data-model.md` | §1.3 Stable opaque IDs: prefixed ULIDs generated by the app (CHAR(30)) |
| `api/planned/test_planned_data_store.py` | `test_ids_unique_and_time_sortable` | 1 | `docs/design/01-data-model.md` | §1.3: IDs never repeat and sort by creation time (merge-safe, no auto-increment) |
| `api/planned/test_planned_data_store.py` | `test_authorship_is_pseudonymous` | 4 | `docs/design/01-data-model.md` | §1.5/§1.1: created_by is a pseudonymous account id (acct_…), never an email or name |
| `api/planned/test_planned_data_store.py` | `test_retire_not_delete` | 1 | `docs/design/01-data-model.md` | §1.6 Soft delete: rows are retired with a reason; the app offers no hard delete |
| `api/planned/test_planned_data_store.py` | `test_older_schema_refused` | 1 | `docs/design/01-data-model.md` | §7 Schema evolution + design 03 §4.1: a CR whose schema version is older than main's is refused |
| `api/planned/test_planned_data_store.py` | `test_schema_module_exposes_version_and_tables` | 1 | `docs/adr/0006-code-data-split.md` | the data declares its schema version; the schema/validator live in the code repo |
| `api/planned/test_planned_data_store.py` | `test_workflow_tables_not_in_versioned_schema` | 1 | `docs/design/01-data-model.md` | §3.1 Workflow state (CRs, reviews, locks) lives OUTSIDE the versioned data tables |
| `api/planned/test_planned_data_store.py` | `test_forbidden_dolt_procedures_guarded` | 4 | `docs/design/04-security-and-threat-model.md` | §3.6: the api's Dolt user cannot reset --hard, push or alter remotes |
| `api/planned/test_planned_data_store.py` | `test_writes_target_cr_branch_never_main` | 1 | `docs/design/04-security-and-threat-model.md` | §3.6 + FR-20: no direct writes to main; CRs are Dolt branches |
| `api/planned/test_planned_data_store.py` | `test_settings_require_dolt_dsn_outside_dev` | 1 | `docs/design/04-security-and-threat-model.md` | §3.6: Dolt DSN is a required secret outside dev (no defaults, *_FILE capable) |
| `api/planned/test_planned_evidence_links.py` | `test_gov_hosts_are_trusted` | 6 | `docs/design/04-security-and-threat-model.md` | §3.9 Trusted-source list: https hosts whose final label is exactly gov |
| `api/planned/test_planned_evidence_links.py` | `test_untrusted_and_lookalike_hosts_do_not_match` | 25 | `docs/design/04-security-and-threat-model.md` | §3.9 Trusted-source list: look-alike suffix, userinfo, trailing dot, IDN, IP and http forms do not match |
| `api/planned/test_planned_evidence_links.py` | `test_named_hosts_are_exact` | 1 | `docs/adr/0014-trusted-source-content.md` | CourtListener is listed; a host outside .gov is trusted only when the list names it exactly |
| `api/planned/test_planned_evidence_links.py` | `test_unlisted_url_content_is_never_requested` | 1 | `docs/adr/0014-trusted-source-content.md` | content of a URL outside the trusted list is never requested |
| `api/planned/test_planned_evidence_links.py` | `test_redirect_off_the_trusted_list_is_refused` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9 Trusted-source list: every redirect hop must be listed, so a redirect cannot leave the tier |
| `api/planned/test_planned_evidence_links.py` | `test_trusted_host_resolving_to_private_address_is_refused` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: a listed host that resolves to a non-public address is refused |
| `api/planned/test_planned_evidence_links.py` | `test_extracted_page_text_is_plain` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: extracted content is returned as plain text, never HTML |
| `api/planned/test_planned_evidence_links.py` | `test_oversized_source_is_refused` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: extraction enforces a size cap |
| `api/planned/test_planned_evidence_links.py` | `test_redirect_bypass_targets_are_refused` | 4 | `docs/design/04-security-and-threat-model.md` | §3.9 Trusted-source list: look-alike, plain-http and userinfo redirect targets are refused |
| `api/planned/test_planned_evidence_links.py` | `test_second_redirect_hop_is_checked` | 2 | `docs/design/04-security-and-threat-model.md` | §3.9 Trusted-source list: a later hop that leaves the list or resolves privately is refused |
| `api/planned/test_planned_evidence_links.py` | `test_redirect_within_the_list_is_followed` | 2 | `docs/design/04-security-and-threat-model.md` | §3.9 Trusted-source list: redirects that stay on the list are followed, relative ones included |
| `api/planned/test_planned_evidence_links.py` | `test_file_pin_hashes_bytes_and_stores_no_text` | 1 | `docs/design/02-evidence-pointers.md` | §6: files are pinned by the sha256 of their bytes, with a hash per passage and no source text |
| `api/planned/test_planned_evidence_links.py` | `test_page_pin_ignores_markup_and_whitespace_noise` | 1 | `docs/design/02-evidence-pointers.md` | §6: a page is pinned on its normalised main text, so changes outside it do not register |
| `api/planned/test_planned_evidence_links.py` | `test_change_to_cited_passage_requires_revalidation` | 5 | `docs/design/02-evidence-pointers.md` | §6: an unchanged cited passage keeps the item approved; a changed or missing one requires re-validation |
| `api/planned/test_planned_evidence_links.py` | `test_changed_cited_passage_is_not_repinned` | 1 | `docs/design/02-evidence-pointers.md` | §6: a changed cited passage is never re-pinned automatically |
| `api/planned/test_planned_evidence_links.py` | `test_fetch_failure_keeps_status_without_excerpt` | 8 | `docs/design/02-evidence-pointers.md` | §6: a failed fetch is not a change; the status is kept and no excerpt is shown |
| `api/planned/test_planned_evidence_links.py` | `test_approval_requires_the_confirmed_version` | 1 | `docs/design/03-contribution-and-review.md` | §7: approval pins the exact version the reviewer confirmed |
| `api/planned/test_planned_evidence_links.py` | `test_stale_excerpt_is_hidden_at_once` | 1 | `docs/design/02-evidence-pointers.md` | §5: a change to the cited passage drops the cached excerpt at once, before the TTL ends |
| `api/planned/test_planned_evidence_links.py` | `test_failed_fetch_hides_the_cached_excerpt` | 1 | `docs/design/02-evidence-pointers.md` | §6: a failed fetch drops the cached excerpt without changing the item's status |
| `api/planned/test_planned_evidence_links.py` | `test_reapproval_requires_the_new_pin` | 1 | `docs/design/03-contribution-and-review.md` | §7: a changed item is re-approved only by another reviewer confirming the new pinned version |
| `api/planned/test_planned_evidence_links.py` | `test_trusted_proposal_records_hash` | 2 | `docs/design/02-evidence-pointers.md` | §7: a proposal on a trusted host (EDGAR, other .gov) is fetched and pinned, with no copy kept |
| `api/planned/test_planned_evidence_links.py` | `test_trusted_proposal_with_failed_fetch_is_not_pinned` | 1 | `docs/design/02-evidence-pointers.md` | §6-§7: a failed fetch leaves a trusted-host proposal unpinned, with no copy kept |
| `api/planned/test_planned_evidence_links.py` | `test_non_public_addresses_refused` | 16 | `docs/design/04-security-and-threat-model.md` | §3.9 Address guard: non-public IPv4, IPv6 and mapped addresses are refused |
| `api/planned/test_planned_evidence_links.py` | `test_mixed_answers_refused` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: one non-public answer among several refuses the name |
| `api/planned/test_planned_evidence_links.py` | `test_other_ports_and_schemes_refused` | 3 | `docs/design/04-security-and-threat-model.md` | §3.9: only http and https on ports 80 and 443 |
| `api/planned/test_planned_evidence_links.py` | `test_connects_to_the_checked_address` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: the connection uses the address that was checked; a second lookup cannot change it |
| `api/planned/test_planned_evidence_links.py` | `test_redirect_to_private_address_is_not_followed` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: each redirect is checked again |
| `api/planned/test_planned_evidence_links.py` | `test_redirect_limit` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: at most three redirects are followed |
| `api/planned/test_planned_evidence_links.py` | `test_head_then_get_without_reading_the_body` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: HEAD first, GET as a fallback, and the response body is never read |
| `api/planned/test_planned_evidence_links.py` | `test_no_cookies_or_credentials_sent` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: no cookies or credentials are sent |
| `api/planned/test_planned_evidence_links.py` | `test_timeouts_are_short` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9: short timeouts |
| `api/planned/test_planned_evidence_links.py` | `test_link_check_rate_limits` | 2 | `docs/design/04-security-and-threat-model.md` | §3.9: rate limits per domain and per account |
| `api/planned/test_planned_evidence_links.py` | `test_ambiguous_results_are_unknown_or_alive` | 10 | `docs/design/02-evidence-pointers.md` | §6: refusals, server errors, timeouts and a single 404 are unknown, never dead |
| `api/planned/test_planned_evidence_links.py` | `test_repeated_gone_is_dead` | 3 | `docs/design/02-evidence-pointers.md` | §6: only repeated 404 or 410 is dead |
| `api/planned/test_planned_evidence_links.py` | `test_submitter_view_is_reduced` | 1 | `docs/design/02-evidence-pointers.md` | §6: the submitter sees only alive, dead or unknown, with no status text, timing or headers |
| `api/planned/test_planned_evidence_links.py` | `test_dead_link_only_warns` | 1 | `docs/design/02-evidence-pointers.md` | §6: a dead link warns reviewers and never rejects or removes the item |
| `api/planned/test_planned_evidence_links.py` | `test_rendered_link_attributes` | 1 | `docs/design/02-evidence-pointers.md` | §6 Link rules: rel attributes and a visible domain |
| `api/planned/test_planned_evidence_links.py` | `test_blocked_domain` | 1 | `docs/design/02-evidence-pointers.md` | §6 Link rules: a blocked domain cannot be proposed and is not rendered as a link |
| `api/planned/test_planned_evidence_links.py` | `test_lookalike_domain_warning` | 1 | `docs/design/02-evidence-pointers.md` | §6 Link rules: an internationalised domain shows its Punycode form and a warning |
| `api/planned/test_planned_evidence_links.py` | `test_save_to_wayback_is_a_link_only` | 1 | `docs/design/02-evidence-pointers.md` | §7: readers are offered a save-to-Wayback link that their own browser opens |
| `api/planned/test_planned_evidence_links.py` | `test_proposal_of_unlisted_url_reads_no_content` | 1 | `docs/design/02-evidence-pointers.md` | §7: proposing an unlisted URL reads nothing from it |
| `api/planned/test_planned_evidence_links.py` | `test_submission_queues_archive_copy` | 2 | `docs/design/02-evidence-pointers.md` | §7: submission queues the archive request and does not wait for it |
| `api/planned/test_planned_evidence_links.py` | `test_archive_queue_failure_does_not_block_submission` | 1 | `docs/design/02-evidence-pointers.md` | §7: a queue that is down never blocks a submission |
| `api/planned/test_planned_evidence_links.py` | `test_archive_request_goes_to_the_fixed_host` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9 Archive request: only the fixed archive host is contacted and only the archive URL is kept |
| `api/planned/test_planned_evidence_links.py` | `test_failed_archive_request_is_ignored` | 5 | `docs/design/02-evidence-pointers.md` | §7: a refused or failed archive request records nothing and raises nothing |
| `api/planned/test_planned_evidence_links.py` | `test_fetch_worker_is_hardened` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9 Containment: the fetch worker is hardened like the other containers |
| `api/planned/test_planned_evidence_links.py` | `test_file_is_hashed_before_parsing` | 2 | `docs/design/02-evidence-pointers.md` | §6: a file is hashed before it is parsed; a mismatch is never parsed for readers |
| `api/planned/test_planned_evidence_links.py` | `test_other_content_types_are_refused` | 6 | `docs/design/04-security-and-threat-model.md` | §3.9 Containment: only HTML, text and PDF are extracted; archives are never unpacked |
| `api/planned/test_planned_evidence_links.py` | `test_reader_view_relays_nothing` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9 Containment: readers get plain text and an outbound link, never relayed source material |
| `api/planned/test_planned_evidence_links.py` | `test_only_the_shared_function_makes_outbound_requests` | 1 | `docs/design/04-security-and-threat-model.md` | §3.9 Outbound access: no code path outside the shared function makes outbound requests |
| `api/planned/test_planned_evidence_links.py` | `test_flag_route_requires_identity` | 1 | `docs/design/03-contribution-and-review.md` | §11 Flags: route POST /api/catalog/items/{id}/flags requires an identity |
| `api/planned/test_planned_evidence_links.py` | `test_flag_reason_codes` | 4 | `docs/design/03-contribution-and-review.md` | §11 Flags: any account can flag an approved item with a listed reason |
| `api/planned/test_planned_evidence_links.py` | `test_flag_refusals` | 1 | `docs/design/03-contribution-and-review.md` | §11 Flags: an unknown reason and a flag on an unapproved item are refused |
| `api/planned/test_planned_evidence_links.py` | `test_flag_limits_per_account` | 1 | `docs/design/03-contribution-and-review.md` | §11 Flags: per-account limits, including one open flag per account per item |
| `api/planned/test_planned_evidence_links.py` | `test_flag_threshold_queues_rereview` | 1 | `docs/design/03-contribution-and-review.md` | §11 Flags: a threshold of distinct accounts returns the item to review without rejecting it |
| `api/planned/test_planned_evidence_links.py` | `test_flag_cannot_be_resolved_by_flagger_or_author` | 2 | `docs/design/03-contribution-and-review.md` | §11 Flags: neither the flagger nor the item's author can resolve a flag |
| `api/planned/test_planned_evidence_links.py` | `test_flag_resolution_requires_reviewer_and_reason` | 1 | `docs/design/03-contribution-and-review.md` | §11 Flags: a reviewer resolves a flag with a reason; other accounts cannot |
| `api/planned/test_planned_no_doc_storage.py` | `test_no_source_text_columns_in_schema` | 1 | `docs/adr/0001-no-document-storage.md` | + 01 §5 I8: no table has a column that could hold source text |
| `api/planned/test_planned_no_doc_storage.py` | `test_quote_text_anchor_off_by_default_and_capped` | 1 | `docs/design/01-data-model.md` | §5 I8: anchor.quote_text allowed only if OD-1 selects it, capped at 64 chars; default OFF |
| `api/planned/test_planned_no_doc_storage.py` | `test_excerpt_cache_is_ttl_and_memory_only` | 1 | `docs/design/02-evidence-pointers.md` | §5.4: resolved excerpts live only in an in-memory TTL cache (default 24h), never on disk |
| `api/planned/test_planned_no_doc_storage.py` | `test_valkey_excerpt_db_not_persisted` | 1 | `docs/design/02-evidence-pointers.md` | §5.4: the Valkey excerpt DB runs with appendonly no and no RDB snapshots |
| `api/planned/test_planned_no_doc_storage.py` | `test_fabricated_quote_is_not_displayed` | 1 | `docs/adr/0001-no-document-storage.md` | a fabricated quote cannot be displayed as source text; mismatch against the live text shows nothing |
| `api/planned/test_planned_no_doc_storage.py` | `test_source_corrections_propagate` | 1 | `docs/adr/0001-no-document-storage.md` | source corrections propagate: re-resolution after the source changes returns the new text, not a stored copy |
| `api/planned/test_planned_no_doc_storage.py` | `test_backup_manifest_excludes_resolver_cache` | 1 | `docs/design/00-SDD.md` | D1/D2 + design 06 §3: restic/pg_dump backups of the data never include a resolver cache |
| `api/planned/test_planned_pointers.py` | `test_resolve_route_returns_locator_and_job` | 1 | `docs/design/02-evidence-pointers.md` | §5 Resolution protocol: GET /api/pointer/{id}/resolve returns the locator immediately plus a job ID |
| `api/planned/test_planned_pointers.py` | `test_pointer_anatomy` | 1 | `docs/design/02-evidence-pointers.md` | §2 Pointer anatomy: key + locator + optional anchor + pin(sha256, extractor@version, retrieved_at) |
| `api/planned/test_planned_pointers.py` | `test_stable_key_per_adapter` | 4 | `docs/design/02-evidence-pointers.md` | §4 Adapters: stable keys are validated per adapter (doj EFTA id, courtlistener, edgar, wayback) |
| `api/planned/test_planned_pointers.py` | `test_quote_hash_anchor_roundtrip_and_no_text` | 1 | `docs/design/02-evidence-pointers.md` | §3 Option C: hashed shingles, no source text in the anchor, re-findable after text shifts |
| `api/planned/test_planned_pointers.py` | `test_empty_extraction_falls_back_to_page_level` | 1 | `docs/design/02-evidence-pointers.md` | §3 Option A fallback: scan-only page without text yields page-level anchor, never a fabricated span |
| `api/planned/test_planned_pointers.py` | `test_change_detection` | 6 | `docs/design/02-evidence-pointers.md` | §6 Change detection (FR-8): moved / changed / broken classification |
| `api/planned/test_planned_pointers.py` | `test_withdrawn_is_never_restored` | 1 | `docs/design/02-evidence-pointers.md` | §6 + ADR-0003: withdrawn source content is never restored, no cached copy served |
| `api/planned/test_planned_pointers.py` | `test_only_verification_outcome_persisted` | 1 | `docs/design/02-evidence-pointers.md` | §5.5 Resolution: only the verification outcome is written durably |
| `api/planned/test_planned_pointers.py` | `test_cannot_cite_unapproved_item` | 3 | `docs/adr/0007-evidence-catalog.md` | citation is gated by catalog review_state == approved |
| `api/planned/test_planned_pointers.py` | `test_after_the_fact_rejection_cascades` | 1 | `docs/design/03-contribution-and-review.md` | §7 Catalog review: rejecting an approved source/item marks every dependant broken and queues re-review |
| `api/planned/test_planned_redaction.py` | `test_lint_scope_is_user_authored_fields_only` | 1 | `docs/adr/0003-redaction-is-the-publishers-job.md` | human review + lints apply to USER-AUTHORED fields only, never to source documents |
| `api/planned/test_planned_redaction.py` | `test_pii_lint_flags_patterns_not_names` | 1 | `docs/adr/0003-redaction-is-the-publishers-job.md` | + 01 §5 I7: there is no victim-name list and no machine screening of names; the PII lint flags patterns only |
| `api/planned/test_planned_redaction.py` | `test_graph_review_checklist_items` | 1 | `docs/design/03-contribution-and-review.md` | §6: the graph reviewer checklist has the five documented items |
| `api/planned/test_planned_redaction.py` | `test_approve_requires_complete_checklist` | 1 | `docs/design/03-contribution-and-review.md` | §6 + ADR-0003: approve is refused until every checklist item is ticked |
| `api/planned/test_planned_redaction.py` | `test_takedown_needs_two_admins` | 1 | `docs/design/06-operations.md` | §6 takedown runbook step 3 + FR-41: main rewrite needs two distinct admins |
| `api/planned/test_planned_redaction.py` | `test_takedown_reason_category_is_controlled` | 3 | `docs/design/06-operations.md` | §5 + FR-41/NFR-7: every takedown is logged in the transparency log with a public reason category |
| `api/planned/test_planned_redaction.py` | `test_withdrawn_pointer_breaks_dependants_and_has_no_restore` | 1 | `docs/adr/0003-redaction-is-the-publishers-job.md` | + design 02 §6: pointers to items the source withdraws break by design (status broken, banner, no restore API) |
| `edge/test_edge_planned_bff.py` | `test_session_cookie_name` | 1 | `docs/design/04-security-and-threat-model.md` | §3.3 session cookie is named __Host-corroborate_session (oauth2-proxy.cfg currently sets __Host-corroborate) |
| `edge/test_edge_planned_bff.py` | `test_logout_invalidates_server_session` | 1 | `docs/design/04-security-and-threat-model.md` | §6.5 logout invalidates the server session (replaying the cookie -> 401) |
| `edge/test_edge_planned_bff.py` | `test_no_jwt_reaches_the_browser` | 1 | `docs/adr/0010-bff-sessions.md` | + NFR-2: the browser never sees an access, refresh or ID token (no JWT in any response) |

## Retired tests

Retired on 2026-12-22 because ADR-0014 contradicts them: the server does not capture submitted pages.

| Test (formerly in `api/planned/test_planned_capture.py`) | Reason | Now covered by |
|---|---|---|
| `test_existing_capture_reused` | required the server to look up and reuse a Wayback capture of any URL; it reads nothing from such a URL, and the archive request is a separate best-effort job | `test_proposal_of_unlisted_url_reads_no_content` |
| `test_new_capture_records_hash` | required a capture and a hash for any URL; content outside the trusted list is never read. The hash requirement remains for trusted hosts, EDGAR included | `test_trusted_proposal_records_hash`, `test_unlisted_url_content_is_never_requested`, `test_file_pin_hashes_bytes_and_stores_no_text` |
| `test_wayback_refusal_means_page_level_only` | page-level only was the fallback when capture failed; it is now the rule outside the trusted list, and a failed fetch leaves a trusted-host proposal unpinned | `test_proposal_of_unlisted_url_reads_no_content`, `test_trusted_proposal_with_failed_fetch_is_not_pinned` |

Replaced rather than retired: `test_ssrf_private_ranges_refused` and `test_ssrf_dns_rebinding_and_redirects` guarded a capture step that no longer exists. The same guard, in one shared outbound function, applies to the liveness check, the fetcher and the archive request: `test_non_public_addresses_refused`, `test_mixed_answers_refused`, `test_connects_to_the_checked_address`, `test_redirect_to_private_address_is_not_followed`, `test_trusted_host_resolving_to_private_address_is_refused`.

