"""Validate a batch of file-like objects. First metadata error wins even after a mix."""

import io

from boundeval.model import cube

repo = "boltons"
source = "boltons/ioutils.py"
target = "MultiFileReader.__init__"
test = "tests/test_ioutils.py"


def oracle(w):
    if 2 in w:
        return "io" + str(w.index(2))
    if len(set(w)) > 1:
        return "mixed"
    return "bytes" if w and w[0] == 0 else "text"


def spec():
    return cube(6, range(3), oracle, ordered=True)


class Input:
    def __init__(self, i, x):
        self.i, self.x = i, x

    def read(self, *args):
        return "" if self.x else b""

    def seek(self, *args):
        pass

    @property
    def encoding(self):
        if self.x == 2:
            raise OSError(self.i)
        return "utf-8" if self.x else None


def prepare():
    import boltons.ioutils as mod

    raw = mod.is_text_fileobj
    trace = []

    def probe(f):
        trace.append(f.i)
        return raw(f)

    mod.is_text_fileobj = probe

    def run(w):
        trace.clear()
        data = [Input(i, x) for i, x in enumerate(w)]
        try:
            reader = mod.MultiFileReader(*data)
            assert reader._fileobjs == tuple(data) and reader._index == 0
            val = reader.read()
            kind = "text" if type(val) is str else "bytes" if type(val) is bytes else "other"
        except OSError as e:
            kind = "io" + str(e.args[0])
        except ValueError as e:
            assert str(e) == "All arguments to MultiFileReader must handle bytes OR text, not a mix"
            kind = "mixed"
        return kind, trace.copy()

    return run


def holdout(rng, count):
    from boltons.ioutils import MultiFileReader

    run = prepare()
    for i in range(count):
        w = [rng.randrange(3 if i % 4 == 0 else 2) for _ in range(rng.randrange(41))]
        if run(w)[0] != oracle(w):
            return dict(index=i, w=w)
        if i % 10 == 0:
            try:
                MultiFileReader(Input(0, 2), None)
            except TypeError:
                pass
            else:
                return dict(index=i, error="validation precedence")
    return None


def workloads():
    from boltons.ioutils import MultiFileReader

    def make(cls):
        items = [cls() for _ in range(128)]
        return lambda: MultiFileReader(*items)

    return {"binary": make(io.BytesIO), "text": make(io.StringIO)}
