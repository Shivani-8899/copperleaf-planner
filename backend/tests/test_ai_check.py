from app.services.ai_summary import verify

FACTS = {"accuracy": {"model": "7.8%", "baseline": "10.7%"},
         "movers": [{"item": "Lasagna", "change": "+12%"}],
         "next_delivery": {"date": "Thu Dec 3", "cost": "$13,024"}}
MENU = ["Lasagna", "White Pizza (Large)"]


def test_accepts_note_that_only_uses_facts():
    note = "Error fell to 7.8% from 10.7%. Lasagna is up 12%. Thursday Dec 3 delivery costs $13,024."
    assert verify(note, FACTS, MENU, [])["passed"]


def test_rejects_invented_number():
    result = verify("Error fell to 6.9%.", FACTS, MENU, [])
    assert not result["passed"] and result["unmatched_numbers"] == [6.9]


def test_rejects_item_not_in_facts():
    result = verify("White Pizza (Large) sales will double.", FACTS, MENU, [])
    assert not result["passed"] and result["unknown_names"] == ["White Pizza (Large)"]
