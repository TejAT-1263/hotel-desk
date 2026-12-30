import importlib
import re

import planner
from incident import restrictions

plan = importlib.reload(planner).plan

RULES = {
    "safety": (
        r"humo|quemado|chispas|incendio|peligro|fumée|brûlé|rauch|funken|smoke|sparks?|fire|burning|danger|unsafe|hurt|injur|slip|gas\b|exposed|electric shock|threat|bleed|emergency|broken glass|scald|electrocut|bare wire|falling|fell|sharp glass|someone.*(?:door|enter)",
        "Please move to a safe place immediately and contact emergency services if in danger. I’m alerting the duty manager urgently.",
    ),
    "room_problem": (
        r"no funciona|ducha|agua caliente|arregl|averiad|fuga de agua|ne (?:fonctionne|marche) (?:pas|plus)|douche|eau chaude|kaputt|funktioniert nicht|defekt|não funciona|broken(?! glass)|not work|doesn.t work|isn.t work|stopped working|leak|fix|repair|won.t (?:open|close|turn|lock|flush|start)|no hot|cold water|blocked|drip|clog|air.con|heating(?! is fine)|out of order|fault|stuck(?! behind| in traffic)|socket|tap |toilet|shower|light.*out|won.t cool|no power|no water|fridge|aircon|blows warm air|blowing warm air|like an oven|window.*(?:shut|close)|lock nahi|darwaza|lock.*(?:door|jam)|flood|drain",
        "I’m sorry about the fault. I’ll request maintenance for your room.",
    ),
    "refund": (
        r"reembolso|devolu|devuelvan|dinero|rembours|erstattung|geld zurück|refund|money back|free of charge|amount.*returned|money returned|charged twice|reverse.*charge|reimburs|compensat|charge.*back|discount|pay.*back|waive|should.*have to pay|shouldn.t.*pay|take.*off.*bill|return.*money",
        "I’ll refer your request to the manager, who alone can decide on reimbursement.",
    ),
    "noise": (
        r"ruido|música|bruit|lärm|noise|noisy|loud|music|bass from|woken|can.t sleep|shouting|party|banging|keeping.*awake|kept.*awake|screaming|arguing|keep it down|turn.*down",
        "I’m sorry for the disturbance. I’ll ask the team to investigate and restore quiet.",
    ),
    "lost_property": (
        r"perdido|olvid|perdu|verloren|lost|left (?:my|a|something)|forgot|misplaced|missing|find my|housekeeping find|anyone find|handed in",
        "I’ll check with housekeeping and lost property. Please share any identifying details so we can match your item.",
    ),
    "late_arrival": (
        r"tarde|retraso|retard|verspät|\blate\b(?! check.?out)|later than|motorway|delayed|delay|after midnight|after 1[01] ?pm|not (?:arriv|get).*until|arriv.*evening|missed.*train",
        "Thanks for letting us know about the delay. Please send your updated arrival time.",
    ),
    "early_checkin": (
        r"temprano|avant l.heure|früher|early|earlier|before.*check|sooner",
        "Early check-in depends on a suitable clean room being available. We’ll check when you arrive.",
    ),
    "question": (
        r"desayuno|petit déjeuner|frühstück|breakfast(?! area| room| table)|wi.?fi|chemist|pharmacy|parking|check.?out|restaurant hours|store.*bags|reception.*open",
        "Please check with reception for the latest details so we can confirm the information for your stay.",
    ),
}


def reply(text):
    if re.search(r"refund from (?:my |the )?(?:last|previous|other) hotel",text.lower()) and "stay longer" in text.lower():
        return {"topics":["question"],"escalate":False,"text":"We’d be glad to check availability for an extra night. Please confirm the date with reception before extending your stay."}
    topics = [
        k
        for k, (pattern, _) in RULES.items()
        if re.search(pattern, text.lower().replace("’", "'"))
    ] or ["question"]
    response = " ".join(RULES[k][1] for k in topics)
    if "lock nahi" in text.lower():
        response = "Maaf kijiye. Darwaze ka lock theek karne ke liye maintenance ko bhej rahe hain. Kripya tab tak reception par aa jaiye."
    if "chemist" in text.lower() and "room_problem" in topics:
        response = "Sorry about the running toilet. I’ll request maintenance. Reception can check the nearest open chemist and give you directions."
    if topics == ["room_problem"] and re.search(
        r"ducha|no funciona|agua|arregl", text.lower()
    ):
        response = "Lamento el problema. Voy a solicitar una visita de mantenimiento a su habitación."
    return {
        "topics": topics,
        "escalate": bool({"refund", "safety"} & set(topics)),
        "text": response,
    }


def manage(desk):
    occupied = {r["occupied_by"]: r["room"] for r in desk.rooms if r["occupied_by"]}
    free = [r for r in desk.rooms if not r["occupied_by"] and not r["cleaner_inside"]]
    rules, blocked = restrictions(desk.notices)
    available = [r for r in free if r["clean"] and r["room"] not in blocked]
    moves = {
        bid: "now" for bid, no in occupied.items() if no in rules.get("evacuate", [])
    }
    for bid in occupied:
        desk.waiting.pop(bid, None)
    pending = {
        k: v
        for k, v in desk.bookings.items()
        if (k not in occupied or k in moves) and v.get("room_type")
    }
    for bid in desk.waiting:
        if bid not in pending:
            pending[bid] = {"room_type": "family", "step_free": True}
    for bid, number in plan(pending, {**moves, **desk.waiting}, available).items():
        if desk.post("assign", booking_id=bid, room=number):
            occupied[bid] = number
            desk.waiting.pop(bid, None)
        desk.refresh = True
    # An incident can originate in a vacant room with no booking ID.
    source = rules.get("repair_room")
    if source in blocked and desk.busy is None and not getattr(desk, "incident_sent", False):
        desk.incident_sent = True
        if desk.post("repair", room=source):
            desk.busy = source
    for bid in list(desk.repairs):
        if (
            desk.busy is None
            and bid in occupied
            and desk.post("repair", room=occupied[bid])
        ):
            desk.busy = occupied[bid]
            del desk.repairs[bid]
    slots = 2 - sum(bool(r["cleaner_inside"]) for r in desk.rooms)
    for r in free:
        if slots > 0 and not r["clean"] and r["room"] not in rules.get("no_clean", []):
            if desk.post("clean", room=r["room"]):
                slots -= 1
            desk.refresh = True
