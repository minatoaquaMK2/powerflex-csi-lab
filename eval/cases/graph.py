"""Can a chosen set of service sites cover every client via an outgoing edge?"""

from boundeval.model import cube

repo = "networkx"
source = "networkx/algorithms/dominating.py"
target = "is_dominating_set"
test = "networkx/algorithms/tests/test_dominating.py"


def spec():
    # 4 service sites, 2 other nodes. Each answer describes that site's outgoing client set.
    def covered(w):
        return str(all(any(mask & (1 << client) for mask in w) for client in range(2)))

    return cube(4, range(4), covered)


def prepare():
    import networkx as nx

    class Observed(nx.DiGraph):
        def __getitem__(self, i):
            self.reads.append(i)
            return super().__getitem__(i)

    def run(w):
        g = Observed()
        g.add_nodes_from(range(6))
        for node, mask in enumerate(w):
            g.add_edges_from((node, 4 + i) for i in range(2) if mask & (1 << i))
        g.reads = []
        result = nx.is_dominating_set(g, range(4))
        assert type(result) is bool
        return str(result), g.reads

    return run


def holdout(rng, count):
    import networkx as nx

    for i in range(count):
        n = rng.randrange(0, 25)
        G = [nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph][i % 4]()
        G.add_nodes_from(range(n))
        p = rng.choice((0, 0.05, 0.45, 1))
        G.add_edges_from((u, v) for u in range(n) for v in range(n) if rng.random() < p)
        raw = [v for v in range(n) if rng.random() < 0.55] + [-1, -1]
        sites = set(raw) & set(G)
        expect = all(v in sites or any(G.has_edge(u, v) for u in sites) for v in G)
        if nx.is_dominating_set(G, iter(raw + raw)) is not expect:
            return dict(index=i, n=n, sites=raw, edges=list(G.edges()))
    return None


def workloads():
    import networkx as nx

    def make(dense):
        g = nx.DiGraph()
        g.add_nodes_from(range(192))
        sites = tuple(range(96))
        if dense:
            g.add_edges_from((u, v) for u in sites for v in range(96, 192))
        else:
            g.add_edges_from((u, u + 96) for u in sites)
        return lambda: nx.is_dominating_set(g, sites)

    return {"dense": make(True), "sparse": make(False)}
