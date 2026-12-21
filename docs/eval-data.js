const evidence = {
  "graph": {
    "goal": "probes",
    "tlc": true,
    "case": "graph",
    "repo": "networkx",
    "source": "networkx/algorithms/dominating.py",
    "target": "is_dominating_set",
    "revision": "4fa222d2fb157e1b7f8c753c9f92e5907d1ddeb4",
    "python": "3.14.6",
    "platform": "Darwin-arm64",
    "worlds": 256,
    "proof_nodes": 434,
    "lower": {
      "total": 620,
      "mass": 256,
      "mean": 2.421875,
      "worst": 4
    },
    "seed": 240122,
    "proposer": "AST",
    "trials": [
      {
        "round": 1,
        "rule": "stream-subtract",
        "patch_sha256": "0715ef6ee8f3046272de7c7c4735c09876f8674432cbd2bdc614f3e0eb643142",
        "observed": {
          "valid": true,
          "total": 620,
          "mass": 256,
          "mean": 2.421875,
          "worst": 4,
          "duplicate_examples": [],
          "worlds": 256,
          "prefixes": 105,
          "profile": {
            "repeated_probes": 0,
            "after_decision": 0
          },
          "holdout": 1500,
          "upstream": 20
        },
        "timing": {
          "dense": {
            "before_ns": 76273.4,
            "after_ns": 7339.5,
            "saving_pct": 90.41,
            "ci95": [
              90.34,
              90.54
            ]
          },
          "sparse": {
            "before_ns": 23337.4,
            "after_ns": 22590.5,
            "saving_pct": 3.37,
            "ci95": [
              2.88,
              4.02
            ]
          }
        },
        "decision": "review"
      }
    ],
    "source_sha256": "ca8441e1609ed3032f26991b2ad368d9fa5dd234d5aba6f4f49b0261c69e47f6",
    "lines": [
      76,
      106
    ],
    "baseline": {
      "valid": true,
      "total": 1024,
      "mass": 256,
      "mean": 4.0,
      "worst": 4,
      "duplicate_examples": [],
      "worlds": 256,
      "prefixes": 341,
      "profile": {
        "repeated_probes": 0,
        "after_decision": 404
      },
      "holdout": 1500,
      "upstream": 20
    },
    "decision": "review",
    "best": "r1"
  },
  "files": {
    "goal": "probes",
    "tlc": true,
    "case": "files",
    "repo": "boltons",
    "source": "boltons/ioutils.py",
    "target": "MultiFileReader.__init__",
    "revision": "c23dbdadb6fecdf505eb4231559561913b84c13f",
    "python": "3.14.6",
    "platform": "Darwin-arm64",
    "worlds": 729,
    "proof_nodes": 190,
    "lower": {
      "total": 1995,
      "mass": 729,
      "mean": 2.736626,
      "worst": 6
    },
    "seed": 240122,
    "proposer": "AST",
    "trials": [
      {
        "round": 1,
        "rule": "lazy-reductions",
        "patch_sha256": "fbaa14267bcca53124446fcc29165cf80886322672de1fd2ba2bae5fa6bff23c",
        "observed": {
          "valid": false,
          "counterexample": {
            "index": 5,
            "world": {
              "answers": [
                0,
                0,
                0,
                0,
                1,
                2
              ],
              "result": "io5",
              "weight": 1,
              "must": []
            },
            "observed": {
              "result": "mixed",
              "trace": [
                0,
                0,
                1,
                2,
                3,
                4
              ]
            },
            "reason": "wrong result or effect"
          }
        },
        "decision": "reject-contract"
      },
      {
        "round": 2,
        "rule": "share-reductions",
        "patch_sha256": "5821ec4bc9173b17dca31bae8a21bd1517c849065f5e5f891ecbedf6b0fc3552",
        "observed": {
          "valid": true,
          "total": 1995,
          "mass": 729,
          "mean": 2.736626,
          "worst": 6,
          "duplicate_examples": [],
          "worlds": 729,
          "prefixes": 190,
          "profile": {
            "repeated_probes": 0,
            "after_decision": 0
          },
          "holdout": 1500,
          "upstream": 82
        },
        "timing": {
          "binary": {
            "before_ns": 28824.5,
            "after_ns": 18784.9,
            "saving_pct": 34.88,
            "ci95": [
              34.5,
              36.0
            ]
          },
          "text": {
            "before_ns": 18528.1,
            "after_ns": 18680.9,
            "saving_pct": -0.64,
            "ci95": [
              -1.6,
              0.48
            ]
          }
        },
        "decision": "review"
      }
    ],
    "source_sha256": "36727e503a7483d1f91efc7cd837e502dc4b560e1bff5f7f9e66cda09421b6bc",
    "lines": [
      542,
      557
    ],
    "baseline": {
      "valid": true,
      "total": 2373,
      "mass": 729,
      "mean": 3.255144,
      "worst": 12,
      "duplicate_examples": [
        0,
        1,
        3
      ],
      "worlds": 729,
      "prefixes": 568,
      "profile": {
        "repeated_probes": 378,
        "after_decision": 378
      },
      "holdout": 1500,
      "upstream": 82
    },
    "decision": "review",
    "best": "r2"
  },
  "volatile": {
    "goal": "probes",
    "tlc": true,
    "case": "volatile",
    "repo": "boltons",
    "source": "boltons/ioutils.py",
    "target": "MultiFileReader.__init__",
    "revision": "c23dbdadb6fecdf505eb4231559561913b84c13f",
    "python": "3.14.6",
    "platform": "Darwin-arm64",
    "worlds": 729,
    "proof_nodes": 169,
    "lower": {
      "total": 1938,
      "mass": 729,
      "mean": 2.658436,
      "worst": 6
    },
    "seed": 240122,
    "proposer": "diff",
    "trials": [
      {
        "round": 1,
        "rule": "diff",
        "patch_sha256": "5821ec4bc9173b17dca31bae8a21bd1517c849065f5e5f891ecbedf6b0fc3552",
        "observed": {
          "valid": false,
          "counterexample": {
            "index": 1,
            "world": {
              "answers": [
                0,
                0,
                0,
                0,
                0,
                1
              ],
              "result": "mixed",
              "weight": 1,
              "must": []
            },
            "observed": {
              "result": "bytes",
              "trace": [
                0,
                1,
                2
              ]
            },
            "reason": "wrong result or effect"
          }
        },
        "decision": "reject-contract"
      }
    ],
    "source_sha256": "36727e503a7483d1f91efc7cd837e502dc4b560e1bff5f7f9e66cda09421b6bc",
    "lines": [
      542,
      557
    ],
    "baseline": {
      "valid": true,
      "total": 1938,
      "mass": 729,
      "mean": 2.658436,
      "worst": 6,
      "duplicate_examples": [],
      "worlds": 729,
      "prefixes": 169,
      "profile": {
        "repeated_probes": 0,
        "after_decision": 0
      },
      "holdout": 1500,
      "upstream": 82
    },
    "decision": "no-improvement",
    "best": "original"
  },
  "stream": {
    "goal": "probes",
    "tlc": true,
    "case": "stream",
    "repo": "more-itertools",
    "source": "more_itertools/more.py",
    "target": "exactly_n",
    "revision": "28ab73678adc39eacc2610bd67c1c4a37def6c28",
    "python": "3.14.6",
    "platform": "Darwin-arm64",
    "worlds": 256,
    "proof_nodes": 325,
    "lower": {
      "total": 1768,
      "mass": 256,
      "mean": 6.90625,
      "worst": 8
    },
    "seed": 240122,
    "proposer": "AST",
    "trials": [],
    "source_sha256": "162286435953bca58f7bc5dee49dd31503f5d9eab8ca3cd7838b141f979c1e89",
    "lines": [
      3000,
      3015
    ],
    "baseline": {
      "valid": true,
      "total": 1768,
      "mass": 256,
      "mean": 6.90625,
      "worst": 8,
      "duplicate_examples": [],
      "worlds": 256,
      "prefixes": 325,
      "profile": {
        "repeated_probes": 0,
        "after_decision": 0
      },
      "holdout": 1500,
      "upstream": 535
    },
    "decision": "saturated",
    "best": "original"
  },
  "stream_time": {
    "goal": "time",
    "tlc": true,
    "case": "stream",
    "repo": "more-itertools",
    "source": "more_itertools/more.py",
    "target": "exactly_n",
    "revision": "28ab73678adc39eacc2610bd67c1c4a37def6c28",
    "python": "3.14.6",
    "platform": "Darwin-arm64",
    "worlds": 256,
    "proof_nodes": 325,
    "lower": {
      "total": 1768,
      "mass": 256,
      "mean": 6.90625,
      "worst": 8
    },
    "seed": 240122,
    "proposer": "diff",
    "trials": [
      {
        "round": 1,
        "rule": "diff",
        "patch_sha256": "09a51441a2a54fb1a8814af7ea704ae1caad5a449348ac305fd7fc8562dfa142",
        "observed": {
          "valid": true,
          "total": 1768,
          "mass": 256,
          "mean": 6.90625,
          "worst": 8,
          "duplicate_examples": [],
          "worlds": 256,
          "prefixes": 325,
          "profile": {
            "repeated_probes": 0,
            "after_decision": 0
          },
          "holdout": 1500,
          "upstream": 535
        },
        "timing": {
          "full": {
            "before_ns": 802.5,
            "after_ns": 443.5,
            "saving_pct": 45.07,
            "ci95": [
              43.34,
              47.22
            ]
          },
          "early": {
            "before_ns": 302.8,
            "after_ns": 202.8,
            "saving_pct": 33.45,
            "ci95": [
              32.11,
              34.11
            ]
          }
        },
        "decision": "review"
      }
    ],
    "source_sha256": "162286435953bca58f7bc5dee49dd31503f5d9eab8ca3cd7838b141f979c1e89",
    "lines": [
      3000,
      3015
    ],
    "baseline": {
      "valid": true,
      "total": 1768,
      "mass": 256,
      "mean": 6.90625,
      "worst": 8,
      "duplicate_examples": [],
      "worlds": 256,
      "prefixes": 325,
      "profile": {
        "repeated_probes": 0,
        "after_decision": 0
      },
      "holdout": 1500,
      "upstream": 535
    },
    "decision": "review",
    "best": "r1"
  }
};
