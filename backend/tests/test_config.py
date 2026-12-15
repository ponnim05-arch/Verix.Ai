from app.config import DEFAULT_REQUIRED, FIELDS, RULE_NAMES, required_fields_from_env, rules_from_env


def test_defaults_enable_every_rule_and_the_standard_required_fields():
    assert rules_from_env({}) == frozenset(RULE_NAMES)
    assert required_fields_from_env({}) == DEFAULT_REQUIRED == ("invoice_number", "date", "total")


def test_rule_list_is_parsed_and_unknown_names_ignored():
    env = {"VERIX_RULES": " totals, DATE ,nonsense,"}
    assert rules_from_env(env) == frozenset({"totals", "date"})


def test_a_rule_list_with_no_known_name_falls_back_to_the_default():
    assert rules_from_env({"VERIX_RULES": "nonsense"}) == frozenset(RULE_NAMES)
    assert rules_from_env({"VERIX_RULES": "   "}) == frozenset(RULE_NAMES)


def test_required_fields_parsed_in_order_unknown_and_duplicates_dropped():
    env = {"VERIX_REQUIRED_FIELDS": "total, gstin ,bogus,total"}
    assert required_fields_from_env(env) == ("total", "gstin")
    assert all(f in FIELDS for f in required_fields_from_env(env))


def test_required_fields_with_no_known_name_fall_back_to_the_default():
    assert required_fields_from_env({"VERIX_REQUIRED_FIELDS": "bogus"}) == DEFAULT_REQUIRED
