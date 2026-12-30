"""Local controller for a single hotel day."""

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

import requests

import policy

BASE = "https://ai-interview.azzurrohotels.com/api/hotel/v1"
LOCAL = Path(".local")


def minutes(clock):
    hour, minute = clock.split(":")[:2]
    return int(hour) * 60 + int(minute)


class API:
    def __init__(self):
        self.http = requests.Session()
        key = os.getenv("HOTEL_KEY") or (LOCAL / "key").read_text().strip()
        self.http.headers["Authorization"] = "Bearer " + key
        self.next_request = 0
        self.now = ""

    def call(self, path, **body):
        time.sleep(max(0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + 0.32
        r = self.http.request(
            "POST" if body else "GET",
            BASE + "/" + path,
            json=body or None,
            timeout=5,
            allow_redirects=False,
        )
        if not r.ok or body:
            print(self.now, path, body, r.status_code, r.text[:300], flush=True)
        if r.status_code == 429:
            self.next_request = time.monotonic() + 2
        r.raise_for_status()
        result = r.json()
        self.now = result.get("hotel_time", self.now)
        return result


class Desk:
    def __init__(self, api):
        self.api = api
        self.bookings = {}
        self.waiting = {}
        self.messages = {}
        self.received = {}
        self.repairs = {}
        self.busy = None
        self.cursor = 0
        self.seen = set()
        self.notices = []
        self.refresh = True
        self.last_rooms = 0
        self.loaded = False
        self.pages = 1
        self.closed = {}
        self.changes = {}
        self.looked_up = {}

    def load_bookings(self):
        page = 1
        bookings = {}
        while True:
            report = self.api.call(f"bookings?page={page}")
            if report.get("page", page) != page:
                raise ValueError("Unexpected report page")
            bookings.update({b["booking_id"]: b for b in report["bookings"]})
            if page >= report.get("pages", 1):
                break
            page += 1
        self.pages = page
        self.bookings = bookings
        self.loaded = True
        print("Loaded", len(bookings), "bookings")

    def recover_missing(self):
        # Some arrival events have no creation event. Only fill missing
        # fields from the hourly report, preserving newer live changes.
        missing = {
            bid
            for bid in self.waiting
            if bid not in self.looked_up
            and not self.bookings.get(bid, {}).get("room_type")
        }
        if not missing:
            return
        self.looked_up.update(dict.fromkeys(missing, True))
        # New booking IDs are on the last page. Limit time spent looking up walk-ins.
        page = self.pages
        while missing:
            report = self.api.call(f"bookings?page={page}")
            for b in report["bookings"]:
                bid = b["booking_id"]
                if bid in missing:
                    self.bookings[bid] = {**b, **self.bookings.get(bid, {})}
                    missing.remove(bid)
            if page >= report.get("pages", 1):
                break
            page += 1
            self.pages = page

    def save(self):
        state = dict(vars(self))
        state.pop("api")
        state["seen"] = list(self.seen)
        tmp = LOCAL / "checkpoint.tmp"
        tmp.write_text(json.dumps(state))
        tmp.replace(LOCAL / "checkpoint.json")

    def restore(self):
        state = json.loads((LOCAL / "checkpoint.json").read_text())
        self.__dict__.update(state)
        self.seen = set(self.seen)
        self.refresh = True

    def event(self, e):
        if e["event_id"] in self.seen:
            return
        print("EVENT", e, flush=True)
        d, kind = e["data"], e["type"]
        bid = d.get("booking_id")
        if kind in ("booking.created", "booking.changed"):
            # Delivery order can differ from hotel time. A late creation
            # must not resurrect a cancellation or undo a newer change.
            if bid in self.closed:
                self.seen.add(e["event_id"])
                return
            entry = self.bookings.setdefault(bid, {})
            fields = d.get("changes", d)
            if "field" in d:
                fields = {d["field"]: d.get("value", d.get("new_value"))}
            times = self.changes.setdefault(bid, {})
            for key, value in fields.items():
                if times.get(key, "") <= e["occurred_at"]:
                    times[key] = e["occurred_at"]
                    entry[key] = value
        elif kind in ("booking.cancelled", "guest.checked_out"):
            self.closed[bid] = kind
            self.waiting.pop(bid, None)
            self.bookings.pop(bid, None)
        elif kind == "guest.arrived" and bid not in self.closed:
            self.waiting[bid] = e["occurred_at"]
        elif kind == "message.received":
            self.messages[d["message_id"]] = d
            self.received[d["message_id"]] = e["occurred_at"]
        elif kind == "repair.finished":
            if self.busy == d["room"]:
                self.busy = None
        elif kind == "notice":
            self.notices.append(d)
            print("NOTICE", d, flush=True)
        self.refresh = True
        self.seen.add(e["event_id"])

    def post(self, path, **body):
        self.refresh = True
        try:
            res = self.api.call(path, **body)
            return not res.get("error") and res.get("ok", True)
        except requests.HTTPError as err:
            detail = err.response.text.lower()
            return (
                path == "reply"
                and "already" in detail
                and err.response.status_code in (400, 409, 422)
            )

    def tick(self):
        while True:
            page = self.api.call(f"events?after={self.cursor}")
            for e in page["events"]:
                self.event(e)
            self.cursor = page["next"]
            if len(page["events"]) < 50:
                break
        importlib.reload(policy)
        for mid, d in list(self.messages.items()):
            answer = policy.reply(d["text"])
            # Brief review window for routine messages. The default is automatic
            # dispatch even if no operator is present. Never delay known hazards.
            if "safety" not in answer["topics"] and minutes(self.api.now) < min(
                minutes(self.received[mid]) + 10, 1316
            ):
                continue
            if "room_problem" in answer["topics"] and not d.get("queued"):
                self.repairs[d["booking_id"]] = True
                d["queued"] = True
            if self.post("reply", message_id=mid, **answer):
                del self.messages[mid]
        self.recover_missing()
        if self.refresh or time.monotonic() - self.last_rooms > 15 or self.waiting:
            self.rooms = self.api.call("rooms")["rooms"]
            self.last_rooms = time.monotonic()
            self.refresh = False
            (LOCAL / "state.json").write_text(
                json.dumps([self.rooms, self.bookings, self.waiting, self.notices])
            )
        policy.manage(self)

    def run(self):
        next_status = 0
        started = self.loaded
        while True:
            try:
                if time.monotonic() >= next_status:
                    status = self.api.call("status")
                    print("STATUS", status, flush=True)
                    if status.get("finished") or status.get("status") in (
                        "finished",
                        "completed",
                    ):
                        if not started and "--wait" in sys.argv:
                            time.sleep(2)
                            continue
                        break
                    next_status = time.monotonic() + 20
                if not started:
                    self.load_bookings()
                    started = True
                self.tick()
                self.save()
            except requests.HTTPError as err:
                if (
                    err.response.status_code == 409
                    and started
                    and "No hotel day" in err.response.text
                ):
                    break
                next_status = 0
            except requests.RequestException as err:
                print("Connection interrupted", type(err).__name__)
                self.refresh = True
            except (
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                SyntaxError,
                OSError,
                ImportError,
            ):
                traceback.print_exc()
            time.sleep(0.65 if self.waiting or self.api.now >= "12:00" else 1.3)


if __name__ == "__main__":
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    desk = Desk(API())
    if "--resume" in sys.argv:
        desk.restore()
    desk.run()
