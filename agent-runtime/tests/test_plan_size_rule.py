from app.security import PLAN_SIZE_RULE


def test_plan_rule_asks_for_the_minimum_and_no_unrequested_work():
    assert "MINIMO" in PLAN_SIZE_RULE and "UNA tarea" in PLAN_SIZE_RULE
    assert "no pidio" in PLAN_SIZE_RULE and "Maximo 5" in PLAN_SIZE_RULE
