"""Small AST proposer for two common patterns. No repository names or target read counts."""

import ast
import difflib


def locate(src, target):
    node = ast.parse(src)
    for name in target.split("."):
        node = next(x for x in node.body if getattr(x, "name", None) == name)
    return node


def diff(src, new, file):
    ast.parse(new)
    return "".join(
        difflib.unified_diff(src.splitlines(True), new.splitlines(True), "a/" + file, "b/" + file)
    )


def segment(src, node):
    return ast.get_source_segment(src, node)


def indent(node):
    return " " * node.col_offset


def propose(src, target, file, feedback):
    fn = locate(src, target)
    lines = src.splitlines(True)
    names = {node.id for node in ast.walk(fn) if isinstance(node, ast.Name)}
    if feedback["repeated_probes"]:
        # Detect two reductions of the same list. Compare lazy evaluation against
        # materializing a single shared result. Exceptions can distinguish them.
        lists = []
        for call in ast.walk(fn):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id in ("all", "any")
                and len(call.args) == 1
                and isinstance(call.args[0], ast.ListComp)
            ):
                lists.append(call.args[0])
        for i, a in enumerate(lists):
            for b in lists[i + 1 :]:
                if ast.dump(a) != ast.dump(b) or a.lineno >= b.lineno:
                    continue
                if a.lineno != a.end_lineno or b.lineno != b.end_lineno:
                    continue
                expr = segment(src, a)
                lazy = lines.copy()
                for c in (a, b):
                    lazy[c.lineno - 1] = lazy[c.lineno - 1].replace(segment(src, c), expr[1:-1], 1)
                verdict = yield "lazy-reductions", diff(src, "".join(lazy), file)
                # Only restore eager evaluation if short-circuiting broke the contract
                # or left a measurable gap caused by repeated reads.
                if verdict is not None and not (
                    verdict["decision"] == "reject-contract"
                    or verdict.get("observed", {}).get("profile", {}).get("repeated_probes")
                ):
                    return
                name = "classifications"
                while name in names:
                    name += "_"
                once = lines.copy()
                for c in (a, b):
                    once[c.lineno - 1] = once[c.lineno - 1].replace(segment(src, c), name, 1)
                line = once[a.lineno - 1]
                once.insert(
                    a.lineno - 1, line[: len(line) - len(line.lstrip())] + name + " = " + expr + "\n"
                )
                yield "share-reductions", diff(src, "".join(once), file)
                return
    if feedback["after_decision"]:
        # Detect empty set difference after an eager union over rows.
        def call(f, name):
            return (
                isinstance(f, ast.Call)
                and ast.unparse(f.func) == name
                and len(f.args) == 1
                and not f.keywords
            )

        for a, r in zip(fn.body, fn.body[1:]):
            if (
                not isinstance(a, ast.Assign)
                or len(a.targets) != 1
                or not call(a.value, "set")
                or not isinstance(r, ast.Return)
            ):
                continue
            inner = a.value.args[0]
            if not call(inner, "chain.from_iterable"):
                continue
            gen = inner.args[0]
            if (
                not isinstance(gen, ast.GeneratorExp)
                or len(gen.generators) != 1
                or gen.generators[0].ifs
            ):
                continue
            cond = r.value
            if (
                not isinstance(cond, ast.Compare)
                or len(cond.ops) != 1
                or not isinstance(cond.ops[0], ast.Eq)
                or ast.unparse(cond.comparators[0]) != "0"
                or not call(cond.left, "len")
            ):
                continue
            sub = cond.left.args[0]
            if (
                not isinstance(sub, ast.BinOp)
                or not isinstance(sub.op, ast.Sub)
                or ast.dump(sub.right)
                != ast.dump(ast.Name(id=ast.unparse(a.targets[0]), ctx=ast.Load()))
            ):
                continue
            if (
                not isinstance(sub.left, ast.BinOp)
                or not isinstance(sub.left.op, ast.Sub)
                or not call(sub.left.left, "set")
            ):
                continue
            loop = gen.generators[0]
            key, source, row = map(ast.unparse, (loop.target, loop.iter, gen.elt))
            if not isinstance(loop.target, ast.Name):
                continue
            remaining = "remaining"
            while remaining in names:
                remaining += "_"
            lead = indent(a)

            def edit(body):
                out = (
                    lines[: a.lineno - 1]
                    + [lead + part + "\n" for part in body]
                    + lines[r.end_lineno :]
                )
                if "chain." not in "".join(out):
                    out = [
                        l.replace("from itertools import chain, ", "from itertools import ")
                        for l in out
                    ]
                return diff(src, "".join(out), file)

            yield (
                "stream-subtract",
                edit(
                    [
                        f"{remaining} = {ast.unparse(sub.left)}",
                        f"for {key} in {source}:",
                        f"    if not {remaining}:",
                        "        return True",
                        f"    {remaining}.difference_update({row})",
                        f"return not {remaining}",
                    ]
                ),
            )
            return
