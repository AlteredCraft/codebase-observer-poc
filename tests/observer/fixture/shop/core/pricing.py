def double(value: int) -> int:
    return value * 2


def negate(value: int) -> int:
    return -value


RULES = {"double": double, "negate": negate}


def apply(rule: str, value: int) -> int:
    return RULES[rule](value)


def unused_helper(value: int) -> int:
    return double(value) + 1
