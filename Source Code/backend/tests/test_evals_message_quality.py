"""The message_quality eval graders (no LLM calls)."""

from evals.suites import message_quality as mq

CASE = {"id": "x", "company": "kidswear", "lead": {"name": "بيبي ستار - Baby Star | فرع مصر الجديدة"}}
SOURCE = '{"lead": "بيبي ستار - Baby Star | فرع مصر الجديدة", "ages": "12 سنة"}'
GOOD = "أهلاً بحضرتك، إحنا مصنع نور. شُفنا بيبي ستار في مصر الجديدة. تحب أبعتلك صور الموديلات لحد 12 سنة؟"


def failed(text: str, rationale: str = "fits") -> list[str]:
    checks = mq.grade(text, case=CASE, source_text=SOURCE, rationale=rationale, language="ar-EG")
    return [name for name, ok in checks.items() if not ok]


def test_a_good_message_passes() -> None:
    assert failed(GOOD) == []


def test_each_rule_catches_its_problem() -> None:
    assert "ends_with_question" in failed("أهلاً بحضرتك، إحنا مصنع نور لملابس الأطفال.")
    assert "no_price_or_link" in failed(GOOD + " خصم 20٪")
    assert "no_invented_numbers" in failed("أهلاً، عندنا ٣٠٠ موديل. تحب تشوفهم؟")
    assert "no_rating_praise" in failed("تقييمكم حلو جداً! تحب تشوف الموديلات؟")
    assert "clean_name" in failed("أهلاً بيبي ستار - Baby Star | فرع مصر الجديدة، تحب تشوف الموديلات؟")
    assert "not_formal_arabic" in failed("السلام عليكم ورحمة الله، نحن مصنع نور. هل تود رؤية المنتجات؟")
    assert "language" in failed("Hello, we are Nour factory. Would you like to see our catalogue?")
    assert "length" in failed("أهلاً " * 100 + "؟")
    assert "not_fallback" in failed(GOOD, rationale="Generic wording: the AI's message broke the rules")


def test_companies_are_valid_profiles() -> None:
    from app.schemas.agent_io import ICP, CompanyProfile

    for company in mq.COMPANIES.values():
        CompanyProfile.model_validate(company["profile"])
        ICP.model_validate(company["icp"])
