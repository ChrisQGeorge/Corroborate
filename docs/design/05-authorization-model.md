# 05 — Authorization model (OpenFGA)

- Status: Draft v0.1
- Date: 2026-12-18
- Parent: SDD §8, doc 03 §2

## Purpose and scope

This document defines the authorisation model of Corroborate, its tuple lifecycle and how it is tested. The engine is OpenFGA ≥1.18, with caches off and a Postgres datastore.

## 1. Model (OpenFGA DSL 1.1)

```fga
model
  schema 1.1

type user

type group
  relations
    define member: [user, group#member]

type platform
  relations
    define admin: [user]
    define moderator: [user, group#member] or admin
    define catalog_reviewer: [user, group#member] or moderator
    define graph_reviewer: [user, group#member] or moderator
    define contributor: [user:*]            # any verified account; suspended users get a `blocked` tuple
    define blocked: [user]
    define can_contribute: contributor but not blocked

type scope                                   # entity / timeline / catalog item / source, keyed "<kind>:<id>"
  relations
    define platform: [platform]
    define owner_group: [group]
    define reviewer: member from owner_group or graph_reviewer from platform
    define locked: [platform]                # tuple present while locked
    define can_review: reviewer
    define can_propose: can_contribute from platform    # lock enforced in the api; see note 1

type change_request
  relations
    define platform: [platform]
    define author: [user]
    define touches: [scope]
    define can_edit: author
    define can_review: can_review from touches but not author
    define can_close: author or moderator from platform

type fork
  relations
    define platform: [platform]
    define maintainer: [user, group#member]
    define can_edit: maintainer
    define can_open_merge_cr: maintainer

type evidence_item
  relations
    define platform: [platform]
    define proposer: [user]
    define can_review: catalog_reviewer from platform but not proposer
    define can_reject_after_approval: catalog_reviewer from platform

type talk_thread
  relations
    define scope: [scope]
    define platform: [platform]
    define can_post: can_contribute from platform
    define can_hide: moderator from platform
```

Note 1: lock semantics ("locked scopes reject non-moderator CRs") is evaluated in the api as `Check(user, can_propose, scope)` OR `Check(user, moderator, platform)` combined with the presence of the `locked` tuple. Expressing "not locked unless moderator" purely in the DSL is possible with an intersection, but it is clearer and safer as one explicit api rule with a unit test. To be finalised in M1 with the OpenFGA model test file.

Note 2: "can review a CR" must hold for **every** scope the CR touches (doc 03 §5). OpenFGA's tupleset-to-userset rewrite `can_review from touches` gives "any" semantics, so the api computes the per-scope requirement: for each touched scope, ≥N approvals from users where `Check(user, can_review, scope)` holds. The engine answers questions; the merge rule lives in the api, with tests.

## 2. Tuple lifecycle
- On registration completion (first `/api/me`): nothing is written; `contributor` is `user:*`.
- Role grants and revocations: moderator actions → tuple writes → audit log.
- `scope_owner` rows (in Dolt, merged on `main`) are mirrored to `scope#owner_group` tuples by a sync job after each merge (idempotent, full reconcile nightly).
- CR creation writes `author` and `touches` tuples; touched scopes are recomputed on every push.

## 3. Testing
An `.fga.yaml` model test file with assertions per role × action (OpenFGA CLI `fga model test`) runs in CI, plus api-level tests for the two rules in notes 1–2.

## Open issues

- The lock rule in §1 note 1 is to be finalised in M1, together with the OpenFGA model test file (§3).
- The model above subtracts `blocked` only from `can_contribute`. The review and moderation relations are to subtract it too when the model is built [Proposed]; the planned test `test_blocked_reviewer_cannot_review` records this.
