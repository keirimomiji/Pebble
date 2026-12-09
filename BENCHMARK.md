# Pebble alpha benchmark

Workshop and Arcade each have two seeded fixture faults and a healthy variant. The same visible actions and outcome checks are used for all selectors. The fixtures label faulty transitions through a separate oracle, which is withheld from action selection. The benchmark measures whether each selector reaches those transitions and whether the checks fire.

The 40-session rows use seeds 42–81 with a 12-action ceiling for each faulty and healthy run. Traces count distinct action sequences on the faulty variant. Coverage counts distinct observable state–action pairs. The false-positive denominator is the number of negative check opportunities across both variants. Inferred and hypothetical findings do not enter that score.

| Fixture | Selector | Unique faults | False positives | Traces | Coverage | Actions | Time | Peak Python |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Workshop | Pebble | 2 | 0 / 1,419 | 35 | 15 | 729 | 141.69 ms | 137.08 KiB |
| Workshop | Random | 2 | 0 / 1,786 | 40 | 15 | 920 | 101.37 ms | 82.79 KiB |
| Workshop | Scripted | 0 | 0 / 800 | 1 | 5 | 400 | 52.47 ms | 35.98 KiB |
| Arcade | Pebble | 2 | 0 / 1,006 | 34 | 15 | 515 | 84.89 ms | 44.06 KiB |
| Arcade | Random | 2 | 0 / 1,079 | 37 | 15 | 552 | 66.64 ms | 45.87 KiB |
| Arcade | Scripted | 0 | 0 / 480 | 1 | 3 | 240 | 37.55 ms | 25.39 KiB |

In a four-session-per-fixture pilot, an independent host interacted with each CLI demo using only visible output. Its traces were replayed against both variants to measure discovery using the same checks. The other selectors used seeds 42–45 for the matched pilot.

| Selector | Workshop faults | Arcade faults | Covered state–action pairs |
| --- | ---: | ---: | --- |
| Pebble | 1 | 1 | 9 Workshop, 12 Arcade |
| Random | 2 | 1 | 12 Workshop, 14 Arcade |
| Scripted | 0 | 0 | 5 Workshop, 3 Arcade |
| Unstructured host | 2 | 2 | 12 Workshop, 14 Arcade |

All 40-session and pilot replays matched. Timing and memory are single local in-process measurements with Python 3.14.6 on Windows. They exclude CLI process startup, browser overhead and any host inference time. The examples are deliberately small, and the aligned fixture checks explain the zero false-positive counts. Pebble triggered the same four faults as random at the larger budget with fewer actions, but took more computation time. The pilot favoured the unstructured host on both examples.

~~~sh
python examples/benchmark.py --host-traces examples/unstructured-baseline.json --out .pebble/benchmark.json
~~~

Pebble's starting comparison draws on random event generation in [Android Monkey](https://developer.android.com/studio/test/other-testing-tools/monkey), scriptless GUI exploration in [TESTAR](https://doi.org/10.1002/stvr.1771), and reproducible browser task environments in [BrowserGym](https://github.com/ServiceNow/BrowserGym). Pebble uses controlled, user-facing actions and configurable traits to produce interpretable traces that can be replayed against revisions.
