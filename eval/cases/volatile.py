"""A stricter compatibility contract for the same constructor. Each epoch has its own probe."""

from boundeval.model import cube

repo = "boltons"
source = "boltons/ioutils.py"
target = "MultiFileReader.__init__"
test = "tests/test_ioutils.py"


def oracle(w):
    n = len(w) // 2
    if 2 in w[:n]:
        return "io" + str(w.index(2))
    if 0 not in w[:n]:
        return "text"
    if 2 in w[n:]:
        return "io" + str(w.index(2))
    return "mixed" if 1 in w[n:] else "bytes"


def spec():
    return cube(6, (0, 1, 2), oracle, ordered=True)


def prepare():
    import boltons.ioutils as mod

    probe = mod.is_text_fileobj
    trace = []

    def observe(f):
        trace.append(f.index + f.visits * f.n)
        return probe(f)

    mod.is_text_fileobj = observe

    class Changing:
        def __init__(self, w, i):
            self.w = w
            self.index = i
            self.n = len(w) // 2
            self.visits = 0

        def read(self, *a):
            return None

        def seek(self, *a):
            pass

        @property
        def encoding(self):
            j = self.index + self.n * self.visits
            self.visits += 1
            if self.w[j] == 2:
                raise OSError(j)
            return "utf-8" if self.w[j] == 1 else None

    def run(w):
        trace.clear()
        try:
            r = mod.MultiFileReader(*(Changing(w, i) for i in range(len(w) // 2)))
            result = "bytes" if type(r._joiner) is bytes else "text"
        except ValueError:
            result = "mixed"
        except OSError as e:
            result = "io" + str(e.args[0])
        return result, trace.copy()

    return run


def holdout(rng, count):
    run = prepare()
    for i in range(count):
        w = [rng.randrange(3) for _ in range(2 * rng.randrange(15))]
        if run(w)[0] != oracle(w):
            return dict(index=i, w=w)
    return None


def workloads():
    # Kept separate so the stricter contract can reject the proposal before any timings.
    from .files import workloads as common

    return common()
