"""Match all known arrivals together, committing only guests at the desk."""

import re

from scipy.optimize import linear_sum_assignment

SIZE = {"single": 1, "double": 2, "family": 3}


def cost(booking, room):
    note = (booking.get("comment") or "").lower()
    if re.search(r"don.t mind where|no floor preference|any floor is fine", note):
        note = ""
    floor = int(room["floor"])
    required = SIZE[booking["room_type"]]
    access = booking.get("step_free") or re.search(
        r"ground|first floor|floor 1|stairs|wheelchair|step.free|low floor|mobility|walking|knee|crutch|no steps|single step",
        note,
    )
    if access and floor != 1 or SIZE[room["type"]] < required:
        return None

    preferred = required
    if re.search(
        r"bigger|larger bed|larger room|separate beds|double|two beds|joining me|two of us|partner.*(?:too|coming|joining)|booked for one but",
        note,
    ):
        preferred = max(required, 2)
    if re.search(
        r"family room|three of us|four of us|extra beds|room for (three|four)|both children|two kids",
        note,
    ):
        preferred = 3
    floors = {1, 2, 3, 4}
    if re.search(r"heights|nothing above|no higher|at most|lower floor|two lowest|looks down", note):
        floors = {1, 2}
    elif re.search(r"floor 3 or|third floor or|high|upper|quiet|street noise|top half", note):
        floors = {3, 4}
    elif re.search(r"top|fourth|floor 4", note):
        floors = {4}
    elif re.search(r"second floor|floor 2", note):
        floors = {2}
    elif re.search(r"third floor|floor 3", note):
        floors = {3}

    penalty = 1000 * int(floor not in floors or SIZE[room["type"]] < preferred)
    # Keep access rooms and larger units in reserve for later bookings.
    return (
        penalty
        + (SIZE[room["type"]] - required) * 10
        + (floor == 1) * 8
        + abs(floor - 2)
    )


def plan(bookings, waiting, rooms):
    if not waiting:
        return {}
    ids = list(waiting) + [
        bid
        for bid, b in bookings.items()
        if bid not in waiting and b.get("status", "expected") == "expected"
    ]
    ids = [bid for bid in ids if bid in bookings]
    if not ids:
        return {}
    matrix = []
    for i, bid in enumerate(ids):
        row = [cost(bookings[bid], r) for r in rooms]
        # One dummy column per booking permits deferral when capacity runs out.
        defer = 1000000 - i if bid in waiting else 10000
        matrix.append(
            [c if c is not None else 10000000 for c in row] + [defer] * len(ids)
        )
    rows, columns = linear_sum_assignment(matrix)
    return {
        ids[i]: rooms[j]["room"]
        for i, j in zip(rows, columns)
        if j < len(rooms) and ids[i] in waiting
    }
