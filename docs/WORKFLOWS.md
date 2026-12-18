# Workflows

## 1. Trip approval (exact business workflow)

```
 Manager                Supervisor                    Manager                 Admin               Driver
 -------                ----------                    -------                 -----               ------
 create trip
 assign Supervisor ---> ASSIGNED_TO_SUPERVISOR
                        assign Driver
                        verify (trip, driver,
                         vehicle, documents)
                        submit to Manager ----------> SUBMITTED_TO_MANAGER
                                                      approve ------------->  MANAGER_APPROVED
                                                      (or reject + reason)    final approve ------> ADMIN_APPROVED
                                                                              (or reject + reason)     start trip
                                                                                                       IN_PROGRESS
                                                                                                       updates, end, completion report
                                                                                                       COMPLETED
```

Rules enforced in `apps/trips/services.py` (one transaction per action, row locked):

- A Manager approval alone never lets the Driver start: `start` works only from `ADMIN_APPROVED`, only for the
  assigned Driver. In `SUBMITTED_TO_MANAGER` or `MANAGER_APPROVED` the API answers 409 and names the missing approval.
- The Admin can only act on trips the Manager has approved; stages cannot be skipped.
- The Supervisor cannot submit to the Manager without a PASSED inspection of the vehicle (default max age 7 days, `TRIP_INSPECTION_VALID_DAYS`).
- Every rejection or correction request needs a reason (5+ characters). Reasons, actors, rounds and status changes are appended to the trip
  approval history; nothing in the API edits or deletes it.
- A Manager **Reject** (`MANAGER_REJECTED`) is final. A Manager **Request correction** (`MANAGER_CORRECTION`) or an Admin rejection (`ADMIN_REJECTED`) returns the trip to its Supervisor, who corrects it, re-verifies and
  resubmits. The round number increases and the earlier verification becomes void.
- Editing trip details, the vehicle, the driver or the supervisor voids the current verification.
- Verification: the Supervisor may only tick an area OK when the automated checks find no problem there
  (licence and vehicle compliance valid on the trip date, no overlapping trip for the driver or vehicle, required
  documents present, verified and unexpired). Submitting re-runs the checks.
- Trips are never deleted; Manager or Admin can cancel until the trip starts.

Start guard additionally checks: driver active with a valid licence, vehicle available, starting odometer not below the
vehicle's recorded reading, and neither driver nor vehicle on another trip in progress.

## 2. Mechanical expense (separate from trip approval)

```
 Driver                      Supervisor                     Manager (ONLY)               Admin
 ------                      ----------                     --------------               -----
 report issue
 submit expense
 (details, amount, bill,
  photos)  PENDING/DRIVER_SUBMITTED
                             verify  PENDING/SUPERVISOR_VERIFIED
                             submit to Manager  PENDING/SUBMITTED_TO_MANAGER
                                                            approve -> APPROVED
                                                            reject (+reason) -> REJECTED       read-only
 resubmit corrected version (new PENDING version; the rejected/returned record stays)
                             return to Driver (+reason, before submit-to-Manager) -> RETURNED (not a decision)
```

- Statuses are exactly Pending, Approved, Rejected; `stage` shows where a pending expense is in the chain.
- Admin can list, open, download files and read history, but every action endpoint returns 403 for Admin, and the
  service layer also refuses any decision not made by a Manager.
- Rules: bill file required, amount above zero, expense date not in the future or before the trip started, no duplicate
  bill number among active expenses of a trip.

## 3. SOS (internal alert only)

```
 Driver                                  Admin / Manager / trip Supervisor
 ------                                  ---------------------------------
 raise SOS (category, description,
  typed location)  --- push+email+SMS -> notified (all Managers, all Admins, the trip's Supervisor)
 OPEN                                    acknowledge  -> ACKNOWLEDGED (first one wins)
                                         record actions taken (called driver, mechanic arranged, ...,
                                           "police informed" as a manual record)
 add notes <-----------------------------> updates in both directions
                                         resolve (summary) -> RESOLVED
```

- The system never contacts the police or any emergency service; the Driver is told to call them directly if needed.
- An SOS is never blocked: without a running trip it is still accepted and every Supervisor is alerted.
- A repeated SOS of the same category from the same driver within `SOS_DUPLICATE_WINDOW_SECONDS` returns the existing alert.
- Alerts nobody acknowledges are re-sent by `remind_unacknowledged_sos` (up to `SOS_MAX_REMINDERS` times).
- SOS endpoints are exempt from rate limiting.

## 4. Notifications

`notify(event, recipients, ...)` stores an in-app notification and one delivery record per channel (push / email / SMS).
Deliveries run after the database transaction commits and never break the business action. Outcomes: `SENT`,
`FAILED` (retryable), `SKIPPED` (no device / email / phone). `NOTIFICATION_MODE=mock` (default) never contacts providers.
