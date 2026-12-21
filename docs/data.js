const lab = {
  "bounds": {
    "nvme": {
      "base": [
        "C.resolve",
        "C.commit",
        "C.receipt",
        "C.poolName",
        "C.install",
        "C.check",
        "C.tail",
        "A.guid",
        "A.byName",
        "A.status",
        "A.publisher",
        "A.map",
        "S.discovery",
        "S.exists",
        "S.registry",
        "S.connect"
      ],
      "rows": [
        {
          "mode": "guarded",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.install",
            "A.guid",
            "A.status",
            "A.map",
            "S.discovery",
            "S.exists",
            "S.registry"
          ],
          "floor": 10
        },
        {
          "mode": "late_gate",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.install",
            "C.tail",
            "A.guid",
            "A.status",
            "A.map",
            "S.discovery",
            "S.exists",
            "S.registry"
          ],
          "floor": 11
        },
        {
          "mode": "churn",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.install",
            "C.check",
            "C.tail",
            "A.guid",
            "A.status",
            "A.publisher",
            "A.map",
            "S.discovery",
            "S.exists",
            "S.registry",
            "S.connect"
          ],
          "floor": 14
        },
        {
          "mode": "pool_fault",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.poolName",
            "C.install",
            "C.check",
            "C.tail",
            "A.guid",
            "A.status",
            "A.publisher",
            "A.map",
            "S.discovery",
            "S.exists",
            "S.registry",
            "S.connect"
          ],
          "floor": 15
        },
        {
          "mode": "exact_slots",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.poolName",
            "C.install",
            "C.check",
            "C.tail",
            "A.guid",
            "A.byName",
            "A.status",
            "A.publisher",
            "A.map",
            "S.discovery",
            "S.exists",
            "S.registry",
            "S.connect"
          ],
          "floor": 16
        }
      ]
    },
    "sdc": {
      "base": [
        "C.resolve",
        "C.commit",
        "C.receipt",
        "C.poolName",
        "C.install",
        "C.check",
        "C.tail",
        "A.guid",
        "A.status",
        "A.publisher",
        "A.map"
      ],
      "rows": [
        {
          "mode": "guarded",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.install",
            "A.guid",
            "A.status",
            "A.map"
          ],
          "floor": 7
        },
        {
          "mode": "late_gate",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.install",
            "C.tail",
            "A.guid",
            "A.status",
            "A.map"
          ],
          "floor": 8
        },
        {
          "mode": "churn",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.install",
            "C.check",
            "C.tail",
            "A.guid",
            "A.status",
            "A.publisher",
            "A.map"
          ],
          "floor": 10
        },
        {
          "mode": "pool_fault",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.poolName",
            "C.install",
            "C.check",
            "C.tail",
            "A.guid",
            "A.status",
            "A.publisher",
            "A.map"
          ],
          "floor": 11
        },
        {
          "mode": "exact_slots",
          "sites": [
            "C.resolve",
            "C.commit",
            "C.receipt",
            "C.poolName",
            "C.install",
            "C.check",
            "C.tail",
            "A.guid",
            "A.status",
            "A.publisher",
            "A.map"
          ],
          "floor": 11
        }
      ]
    }
  },
  "speed": {
    "sdc1": {
      "blocks": 16,
      "ref": 254.261,
      "new": 258.5,
      "gain": 1.0,
      "ci": [
        -0.64,
        4.94
      ]
    },
    "sdc256": {
      "blocks": 16,
      "ref": 174.08,
      "new": 259.694,
      "gain": 53.71,
      "ci": [
        47.32,
        59.26
      ]
    },
    "nvme1": {
      "blocks": 16,
      "ref": 171.587,
      "new": 173.877,
      "gain": 1.05,
      "ci": [
        -2.17,
        7.02
      ]
    },
    "delay": {
      "ref": 26.253466483163905,
      "new": 26.5911671102102,
      "gain": 0.016867956881877477,
      "ci": [
        -1.1267419858305705,
        3.8970252602922084
      ],
      "blocks": 8
    }
  },
  "timing": {
    "1-fatal": {
      "P_us": {
        "blocks": 16,
        "ref": 26.948,
        "new": 16.167,
        "gain": 39.3,
        "ci": [
          37.52,
          40.41
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 61852.4,
        "new": 10531.0,
        "gain": 82.97,
        "ci": [
          82.96,
          82.99
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 509.608,
        "new": 139.25,
        "gain": 72.68,
        "ci": [
          72.67,
          72.68
        ]
      }
    },
    "1-info": {
      "P_us": {
        "blocks": 16,
        "ref": 723.167,
        "new": 702.02,
        "gain": 3.74,
        "ci": [
          0.82,
          5.29
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 63193.1,
        "new": 36652.567,
        "gain": 42.01,
        "ci": [
          41.92,
          42.06
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 526.971,
        "new": 303.538,
        "gain": 42.4,
        "ci": [
          42.39,
          42.41
        ]
      }
    },
    "32-fatal": {
      "P_us": {
        "blocks": 16,
        "ref": 217.291,
        "new": 16.145,
        "gain": 92.55,
        "ci": [
          92.46,
          92.58
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 194603.267,
        "new": 10496.667,
        "gain": 94.61,
        "ci": [
          94.6,
          94.61
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 2233.483,
        "new": 139.033,
        "gain": 93.78,
        "ci": [
          93.77,
          93.78
        ]
      }
    },
    "32-info": {
      "P_us": {
        "blocks": 16,
        "ref": 901.667,
        "new": 707.188,
        "gain": 22.08,
        "ci": [
          21.34,
          23.55
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 195962.333,
        "new": 36608.133,
        "gain": 81.32,
        "ci": [
          81.31,
          81.33
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 2250.717,
        "new": 303.283,
        "gain": 86.53,
        "ci": [
          86.52,
          86.53
        ]
      }
    },
    "256-fatal": {
      "P_us": {
        "blocks": 16,
        "ref": 1679.344,
        "new": 16.209,
        "gain": 99.02,
        "ci": [
          99.01,
          99.04
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 1155139.6,
        "new": 10505.333,
        "gain": 99.09,
        "ci": [
          99.09,
          99.09
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 14570.617,
        "new": 139.067,
        "gain": 99.05,
        "ci": [
          99.05,
          99.05
        ]
      }
    },
    "256-info": {
      "P_us": {
        "blocks": 16,
        "ref": 2382.885,
        "new": 706.562,
        "gain": 70.38,
        "ci": [
          70.05,
          70.95
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 1157432.8,
        "new": 36662.4,
        "gain": 96.83,
        "ci": [
          96.82,
          96.84
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 14590.117,
        "new": 303.467,
        "gain": 97.92,
        "ci": [
          97.92,
          97.92
        ]
      }
    },
    "1024-fatal": {
      "P_us": {
        "blocks": 16,
        "ref": 6681.209,
        "new": 16.708,
        "gain": 99.75,
        "ci": [
          99.74,
          99.76
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 4478799.667,
        "new": 10531.333,
        "gain": 99.76,
        "ci": [
          99.76,
          99.76
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 56838.542,
        "new": 139.167,
        "gain": 99.76,
        "ci": [
          99.76,
          99.76
        ]
      }
    },
    "1024-info": {
      "P_us": {
        "blocks": 16,
        "ref": 7511.031,
        "new": 732.812,
        "gain": 90.18,
        "ci": [
          89.45,
          90.49
        ]
      },
      "bytes": {
        "blocks": 16,
        "ref": 4482471.667,
        "new": 36843.333,
        "gain": 99.18,
        "ci": [
          99.18,
          99.18
        ]
      },
      "allocs": {
        "blocks": 16,
        "ref": 56861.792,
        "new": 304.167,
        "gain": 99.47,
        "ci": [
          99.46,
          99.47
        ]
      }
    }
  }
};
