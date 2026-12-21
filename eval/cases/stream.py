"""Exactly k hits. Iterator position is part of the observable result."""

from boundeval.model import cube

repo = "more-itertools"
source = "more_itertools/more.py"
target = "exactly_n"
test = "tests/test_more.py"


def needed(w, k):
    hits = [i + 1 for i, x in enumerate(w) if x]
    return hits[k] if len(hits) > k else len(w)


def answer(w, k):
    return f"{sum(w) == k}:{needed(w, k)}"


def spec():
    return cube(8, (0, 1), lambda w: answer(w, 3), ordered=True, must=lambda w: range(needed(w, 3)))


def prepare():
    from more_itertools import exactly_n

    def run(w, k=3):
        trace = []

        def stream():
            for i, x in enumerate(w):
                trace.append(i)
                yield x

        result = exactly_n(stream(), k)
        assert type(result) is bool
        return f"{result}:{len(trace)}", trace

    return run


def holdout(rng, count):
    import sys

    from more_itertools import exactly_n

    for k in (-2, sys.maxsize, sys.maxsize + 1):
        try:
            exactly_n([1, 2], k)
        except ValueError:
            pass
        else:
            return dict(k=k, error="expected islice range error")
    run = prepare()
    for i in range(count):
        w = [rng.randrange(2) for _ in range(rng.randrange(65))]
        k = rng.randrange(20)
        if run(w, k)[0] != answer(w, k):
            return dict(index=i, w=w, k=k)
        # Preserve a throwing predicate and the remaining iterator suffix.
        fault = rng.randrange(len(w) + 1)
        calls = []
        items = iter(range(len(w)))

        def pred(j):
            calls.append(j)
            if j == fault:
                raise OSError("predicate")
            return w[j]

        end = needed(w, k)
        try:
            value = exactly_n(items, k, pred)
        except OSError:
            value = "fault"
        expected = "fault" if fault < end else sum(w) == k
        n = min(end, fault + 1)
        if value != expected or calls != list(range(n)) or list(items) != list(range(n, len(w))):
            return dict(index=i, w=w, k=k, fault=fault, calls=calls)
    return None


def workloads():
    from more_itertools import exactly_n

    vals = tuple(i % 3 == 0 for i in range(128))
    return {"full": lambda: exactly_n(iter(vals), 43), "early": lambda: exactly_n(iter(vals), 1)}
