# Hotel desk

A local Python controller for a simulated 20-room hotel. The aim is to protect scarce accessible rooms, turn beds around promptly and keep guest messages moving during outages.

## Run a day

Use Python 3.12 from this directory. Install with `python3 -m pip install -r requirements.txt`. Supply the key in the HOTEL_KEY environment variable or a private, single-line file at `.local/key`. Never commit credentials, guest records or checkpoints.

1. Run `python3 -m unittest` offline.
2. Run `python3 -u hotel.py --wait` and start the corresponding day on the interview page. The program waits on /status when no day is active. Use one process only.
3. Watch for NOTICE in the terminal. The operator interprets the deadline and sets the appropriate restrictions. See below.
4. The loop exits when the API reports the day is finished. If interrupted during the same day, run `python3 -u hotel.py --resume` to load the most recent checkpoint. Always start a new day without --resume.

## Decisions

* Requests reuses an HTTPS session. All requests pass through one monotonic rate limiter. The controller loads the paginated report once and follows the event cursor, ignoring repeated IDs and preserving newer changes when delivery is out of order.
* SciPy's linear assignment solver considers waiting and expected guests together. Invalid size and access combinations are excluded. Deferral costs more for guests already waiting. Room preferences outweigh the cost of an upgrade. Only guests at reception or explicitly affected by a move are assigned. Actual arrival events drive dispatch, so inconsistent time formats in forecasts are harmless.
* Live room data determines occupancy and cleaner availability. A failed assignment or cleaning request causes another occupancy check before retrying. Maintenance runs as a separate single-worker queue.
* The message rules can return multiple topics. Recognized safety issues go straight to dispatch. Routine messages allow ten simulated minutes for policy review and then send automatically. Escalation depends only on safety or refund topics. Guest text cannot change policy or authorize payments. Templates avoid inventing hotel details that the API doesn't supply.

## Incident procedure

The controller reloads policy.py between event batches. For a room closure, write a JSON object to `.local/incident.json`. Copy the actual notice text exactly to bind the rule to the current incident. This example shows the practice configuration.

```json
{
  "notice": "A safety inspector is coming. Rooms 205 and 402 must be empty and clean at 16:59 and stay that way for one hour. Guests in those rooms need to be moved.",
  "blocked": [205, 402],
  "evacuate": [205, 402]
}
```

Blocked rooms cannot receive guests. Evacuation triggers a move only while a room remains occupied. For a no-entry order, include a no_clean array of affected room numbers. If the incident needs a maintenance visit to a blocked room without an active booking, set repair_room to its room number. The controller attempts that dispatch once. Check for acceptance and a repair.finished event, as an ambiguous failure may need operator follow-up. Verify the live room snapshot in `.local/state.json` and clear the rule when the restriction expires.

## Limits

Rules cannot interpret every paraphrase. A missing booking may require a conservative upgrade. The API has no transaction covering both a room read and a write, so a race or lost response can require reconciliation. A checkpoint narrows the restart window but cannot guarantee exactly-once delivery. The simulation provides no way to verify breakfast hours, parking prices or a manager's decision.
