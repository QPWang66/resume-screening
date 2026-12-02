from app.domain.usage import TokenUsage


def test_usage_adds_fieldwise():
    assert TokenUsage(1, 2, 3, 4) + TokenUsage(10, 20, 30, 40) == TokenUsage(11, 22, 33, 44)


def test_zero_is_identity():
    u = TokenUsage(1, 2, 3, 4)
    assert u + TokenUsage.ZERO == u
    assert TokenUsage() == TokenUsage.ZERO
