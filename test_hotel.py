import unittest
from unittest.mock import Mock

from hotel import Desk
from planner import plan
from policy import manage, reply


def room(no, clean=True, occupied=None, cleaner=False):
    kind = ("single", "single", "double", "double", "family")[no % 100 - 1]
    return {
        "room": no,
        "type": kind,
        "floor": no // 100,
        "clean": clean,
        "occupied_by": occupied,
        "cleaner_inside": cleaner,
    }


def booking(kind="single", note="", access=False):
    return {"room_type": kind, "comment": note, "step_free": access}


class HotelTest(unittest.TestCase):
    def setUp(self):
        self.desk = Desk(Mock())
        self.desk.post = Mock(return_value=True)

    def test_capacity(self):
        self.assertEqual(plan({"A": booking("family")}, ["A"], [room(204)]), {})

    def test_access(self):
        for b in [booking(access=True), booking(note="My partner uses a wheelchair")]:
            self.assertEqual(plan({"A": b}, ["A"], [room(201)]), {})

    def test_reserve(self):
        bookings = {"A": booking("double"), "B": booking("double", access=True)}
        self.assertEqual(plan(bookings, ["A"], [room(103), room(305)]), {"A": 305})

    def test_notes(self):
        bookings = {
            "A": booking(note="Need a bigger bed"),
            "B": booking("double", "floor 3 or higher"),
        }
        self.assertEqual(
            plan(bookings, bookings, [room(201), room(203), room(304)]),
            {"A": 203, "B": 304},
        )

    def test_cleaners(self):
        d = self.desk
        d.rooms = [
            room(101, False, "A"),
            room(102, False, cleaner=True),
            room(103, False),
            room(104, False),
        ]
        manage(d)
        d.post.assert_called_once_with("clean", room=103)

    def test_no_move(self):
        d = self.desk
        d.rooms = [room(101, occupied="A"), room(102)]
        d.waiting["A"] = "10:00"
        d.bookings["A"] = booking()
        manage(d)
        d.post.assert_not_called()

    def test_one_repair(self):
        d = self.desk
        d.rooms = [room(101, occupied="A"), room(102, occupied="B")]
        d.repairs = {"A": True, "B": True}
        manage(d)
        manage(d)
        d.post.assert_called_once_with("repair", room=101)
        self.assertEqual(d.repairs, {"B": True})

    def test_cancel(self):
        d = self.desk
        d.bookings["A"] = booking()
        evt = {
            "type": "guest.arrived",
            "event_id": "E1",
            "occurred_at": "10:00",
            "data": {"booking_id": "A"},
        }
        d.event(evt)
        d.event(dict(evt, type="booking.cancelled", event_id="E2"))
        d.event(evt)
        self.assertFalse(d.waiting)

    def test_delayed_creation(self):
        d = self.desk
        d.event(
            {
                "event_id": "1",
                "type": "booking.cancelled",
                "occurred_at": "14:00",
                "data": {"booking_id": "A"},
            }
        )
        d.event(
            {
                "event_id": "2",
                "type": "booking.created",
                "occurred_at": "13:00",
                "data": {"booking_id": "A"},
            }
        )
        self.assertNotIn("A", d.bookings)

    def test_paginated_report(self):
        d = self.desk
        d.api.call.side_effect = [
            {"bookings": [{"booking_id": bid}], "pages": 2, "page": idx}
            for idx, bid in enumerate(["A", "B"], 1)
        ]
        d.load_bookings()
        self.assertEqual(list(d.bookings), ["A", "B"])

    def test_missing_record(self):
        d = self.desk
        d.waiting["A"] = "14:00"
        d.api.call.return_value = {
            "bookings": [{"booking_id": "A", **booking("double")}]
        }
        d.recover_missing()
        self.assertEqual(d.bookings["A"]["room_type"], "double")

    def test_lost_property(self):
        self.assertEqual(
            reply("I left my scarf in the breakfast area.")["topics"], ["lost_property"]
        )

    def test_early_and_late(self):
        self.assertEqual(reply("I won't arrive until late")["topics"], ["late_arrival"])
        self.assertEqual(reply("Can we check in early?")["topics"], ["early_checkin"])

    def test_restriction(self):
        from unittest.mock import patch

        d = self.desk
        d.rooms = [room(201, occupied="A"), room(202), room(301)]
        d.bookings["A"] = booking()
        with patch(
            "policy.restrictions", return_value=({"evacuate": [201]}, {201, 202})
        ):
            manage(d)
        d.post.assert_called_once_with("assign", booking_id="A", room=301)

    def test_spanish_repair(self):
        self.assertEqual(reply("La ducha no funciona")["topics"], ["room_problem"])

    def test_context(self):
        for text, topic in [
            ("We are stuck behind heavy traffic and delayed.", "late_arrival"),
            ("The heating is fine. Please keep it down.", "noise"),
            (
                "I received a refund from my previous hotel. Can I stay longer?",
                "question",
            ),
            ("The system is blowing warm air.", "room_problem"),
            ("Darwaza lock nahi hota.", "room_problem"),
        ]:
            with self.subTest(text=text):
                result = reply(text)
                self.assertEqual(result["topics"], [topic])
                self.assertFalse(result["escalate"])

    def test_partner_and_floor_needs(self):
        guests = {
            "A": booking(note="My partner is coming too"),
            "B": booking(note="Please put me in the top half"),
        }
        self.assertEqual(
            plan(guests, guests, [room(202), room(204), room(402)]),
            {"A": 204, "B": 402},
        )

    def test_vacant_incident(self):
        from unittest.mock import patch

        d = self.desk
        d.rooms = [room(102), room(302)]
        rules = {"repair_room": 302, "evacuate": [102, 302]}
        with patch("policy.restrictions", return_value=(rules, {102, 302})):
            manage(d)
            d.busy = None
            manage(d)
        d.post.assert_called_once_with("repair", room=302)

    def test_topics(self):
        result = reply("The shower is broken and I want my money back.")
        self.assertEqual(set(result["topics"]), {"room_problem", "refund"})
        self.assertTrue(result["escalate"])
        self.assertTrue(reply("Smoke in the corridor")["escalate"])
        self.assertFalse(reply("My train is delayed")["escalate"])


if __name__ == "__main__":
    unittest.main()
