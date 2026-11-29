from src.cutover_service import PaymentEvent, choose_action


def test_short_ttl_with_previous_target_has_a_rollback_action() -> None:
    event = PaymentEvent("pay_42", "checkout.example.com", "edge-new.example.net", "edge-old.example.net", ttl=60)

    assert choose_action(event) == "cutover_with_rollback"


def test_long_ttl_is_held_for_review() -> None:
    event = PaymentEvent("pay_43", "checkout.example.com", "edge-new.example.net", "edge-old.example.net", ttl=900)

    assert choose_action(event) == "hold_for_review"
