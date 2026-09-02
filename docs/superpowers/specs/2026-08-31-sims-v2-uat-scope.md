# SIMS v2 UAT and domain scope

**Status:** Approved scope for implementation planning.

## Scope boundary

Implement the approved Uday fixes and the validated Sangat, Sevadar, catalogue, duplicate-review and permanent-deletion behaviour. Do not implement allocation or placement changes. No production-data migration is required: this v2 schema is not deployed. Update synthetic fixtures and tests instead.

## Person lifecycle

A regular Sangat registration creates one Sangat person. A new Sangat person, including each family member, is checked for likely duplicates before save and again in the authoritative save transaction.

Only the default `SATSANG` waitlist checkbox creates or updates a linked Sevadar record. The first Pipeline record contains only birth year, current occupation and Sevadar email, plus system defaults. All other full-application fields remain unset.

Clearing the checkbox removes only the default waitlist state. It retains the Pipeline Sevadar. Rechecking revives the same waitlist entry, retains contact history and retains the Pipeline record. Other waitlist types are independent.

A direct full application creates an Active Sevadar. A Pipeline becomes Active when an update makes the approved full-application fields complete. Waitlist status does not control full application submission and does not change when activation occurs. Waitlist creation always keeps Pipeline, even when fields happen to be complete.

Required for Pipeline conversion, direct Active creation and promotion to Active:

- centre;
- title;
- gender;
- first name;
- family name;
- birth year;
- current occupation;
- mobile;
- Sevadar email;
- parent or guardian emergency contact when the person is under 14.

Alternative phone and all other full-application fields are optional. A blocked Sevadar cannot be converted to Pipeline by the waitlist action. An existing Sevadar without active Seva requires the three Pipeline fields before conversion. An existing Sevadar with active Seva retains its status; an active Seva must always have an Active Sevadar.

## Ownership and deletion

Email, birth year and current occupation are Sevadar-owned. Emergency contacts are Sevadar-owned. Sangat owns normal identity, family, address, phone-tree and waitlist data.

Sevadar-only deletion permanently removes the Sevadar and Sevadar-owned data, including emergency contacts, certificates, languages, ID cards, profile files, Pipeline fields and linked detailed audit data. It retains Sangat, family, addresses, phone-tree data and the Sangat-owned waitlist entry.

Sangat deletion permanently removes Sangat, linked Sevadar, waitlist data and all linked person data. Person-level soft deletion is removed; child operational soft deletion may remain for history, but cascade person deletion hard-deletes the children.

Only Centre Admin and National Admin may delete. Centre Admin is restricted to local data. A cross-centre high-likelihood duplicate blocks Centre Admin deletion and creates a National Admin review request. National Admin may continue across centres.

Active Seva assignment and active operational placement block deletion. Active Sevadar, attendance, qualifying waitlist and ID-card data require the approved confirmations. An active ID card with attendance linked within the last configurable 90 days blocks deletion when the physical card was not returned.

File deletion uses reversible staging, SQLite deletion commit, physical purge and explicit retry/error handling. Completion is reported only after purge. Retain a non-personal deletion event with actor, timestamp, centre, deletion type, grouped counts and an optional controlled reason code. Remove linked audit rows and personal old/new values.

## Duplicate matching

Use SQLite and application code only. Search all centres, all non-deleted Sangat records and all statuses. Match live during entry and authoritatively before save.

Use a deterministic integer score from 0 to 100. Normalised mobile and email have the strongest weights. Name, suburb and emergency contacts support the score. A high match requires name plus contact-field match; contact alone cannot produce a high match. Name matching is token-aware and phonetic after standard normalisation. Evaluate deterministic phonetic methods using synthetic examples only.

Below the high-likelihood threshold, show an optional warning and allow continuation. At high likelihood, show all candidates and allow either use existing or confirm a separate person. Use-existing opens a review and never overwrites automatically. Resolve each submitted field independently and resolve emergency contacts per contact.

The global threshold is the fallback. A centre override takes precedence. Store thresholds as integers from 0 to 100. Centre Admin may change its centre value. National Admin may change the global value or any centre value. National Viewer is read-only.

Record the complete duplicate review decision: operator, timestamp, candidate set, score, action, field decisions and create/use-existing result. If a detailed review event is linked to a deleted person, remove it with the linked audit data. Retain only the non-personal deletion event.

## Reference domains

Sevadar statuses are the exact visible values `Active`, `Cancelled`, `On Break`, `Pipeline`, `Closed` and `Blocked`. Sangat statuses use `ACTIVE`, `INACTIVE`, `LEFT_COUNTRY`, `OPTOUT`, `MOVED_INTERSTATE` and `UNREACHABLE_BY_PHONE` with human-readable labels.

Gender is `MALE` and `FEMALE`. Title is `MR`, `MRS`, `MS` and `OTHER`. Remove Master Tour Only and External Contractor from functional values and the legacy fixture. Keep the current v2 Waitlist Status, Transport, Emergency Relationship, Seva Status, QR, attendance, card, rotation and authentication values.

Replace SevaRole with the approved Seva-assignment role values: `SEVADAR`, `HEAD_SEVADAR`, `SECOND_INCHARGE`, `RELIEF_SEVADAR`, `ASSISTANT_SECRETARY`, `TREASURER`, `CONVENOR`, `SECRETARY`, `NATIONAL_TREASURER`, `CHAIRMAN`, `REPRESENTATIVE` and `THIRD_INCHARGE`. Do not add a person-level role.

Keep Skill Type retired and remove its unused reference rows. Remove live Sevadar verification and date fields and remove unused legacy Verification Status rows. Keep certificate review and manual certificate verification.

## Centre and catalogue model

Centre classification and hierarchy are separate. Classification is `SATSANG` or `CONSTRUCTION_SITE`. Satsang hierarchy is `PARENT` or `SATELLITE`. A Construction Site has no hierarchy role or parent. A Satellite uses its parent’s data and catalogue; there is no Satellite app instance or Satellite Centre Admin.

Event Type is global within the database and editable only by National Admin. Seva Area is owned by the parent centre. Parent Centre Admin manages its own catalogue; National Admin has an override. A Satellite uses the parent catalogue directly.

A new parent requires an existing parent as the source catalogue. A new Satellite links to its parent catalogue. Machine codes are immutable; names may change. Reorder and reparent Seva Areas within the same Event Type. A parent cannot be deactivated until descendants are handled. Existing records remain visible after deactivation, while inactive values cannot be selected for new records.

Reports use the current Seva Area hierarchy. Existing Seva records follow current renames and reparenting; no assignment-time hierarchy snapshot is stored.

Languages retain the current expanded catalogue. English, Hindi and Punjabi are primary UI choices; Other opens the expanded catalogue.

## Uday fixes

Implement the eleven approved Uday items: certificate/compliance report centre IDs; expired certificates in Sevadar profile PDF; attendance export search; email ownership conflict; Clear All behaviour; legacy ID label; G4 and G5 ownership/migration fixes; relevant experience; and family name. Allocation export and placement work remain excluded.
