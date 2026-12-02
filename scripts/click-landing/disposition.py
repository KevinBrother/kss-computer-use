"""Classify visual counter changes. Only a fully explained triplet may advance."""


def disposition(target, other):
    zero, one = [0, 0, 0], [1, 1, 1]
    if any(v < 0 for v in (*target, *other)):
        return 'unknown', False
    if target == one and other == zero:
        return 'landed', True
    if any(other):
        return 'mislanded', target == zero and other == one
    if any(v > 1 for v in target):
        return 'extra_events', False
    return 'unknown', False
