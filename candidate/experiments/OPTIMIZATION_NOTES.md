# ATLAS-6R cycle time comparison

**Mean simulated cycle time fell from 6.0067 s to 3.8538 s, a 35.84% reduction.** All six scenarios improved. Each comparison used the same Level 1 baseline, with seeds 100 and 101 for each scenario. All 12 final runs passed with zero collisions, zero constraint violations and zero reported XY placement error.

## What changed

The Level 1 controller stopped above each station even on clear routes. Each joint move costs 0.15 s of overhead plus the time required by its slowest motor. The hypothesis was that eliminating avoidable stops and large wrist rotations would save more time than increasing motor speed alone. [Motion model](../../packages/robot-model/index.js#L110)

| Cumulative change | Time (s) | Joint travel (rad) | TCP path (m) | Commands | Time saved vs. Level 1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Level 1 baseline | 6.0067 | 11.8272 | 1.8587 | 7.67 | — |
| Set `speedScale` to 1.0 | 5.1766 | 11.8272 | 1.8586 | 7.67 | 13.82% |
| Try direct and single-waypoint routes first | 3.8940 | 8.7774 | 1.5915 | 5.83 | 35.17% |
| Prefer a higher staged crossing to avoid wrist flips | 3.8538 | 7.9781 | 1.5988 | 5.83 | 35.84% |

The final controller reduced mean joint travel by **32.54%**, tool-center-point (TCP) path length by **13.98%** and command count by **23.99%**, using the benchmark's rounded averages. The benchmark measures simulated motion and gripper time. Extra planning calls consume host CPU time outside that clock.

The [Level 2 validator](../../cli/validate.js#L169) also passed. Its six runs use seed 100 for five scenarios and seed 77 for the fault scenario, yielding 3.8546 s on average (35.83% lower than the saved baseline). The matched 12-run benchmark above uses identical seeds before and after optimization. [Validation record](../../assessment/results.json)

## Results by scenario

Each row averages two successful runs before and after the change.

| Scenario | Before (s) | After (s) | Time saved | Joint travel (rad) | TCP path (m) | Commands |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline` | 4.9653 | 2.8945 | 41.71% | 6.5054 → 5.9021 | 1.5658 → 1.3953 | 7 → 4 |
| `obstacle_barrier` | 6.0508 | 3.4266 | 43.37% | 13.4285 → 8.4068 | 2.0213 → 1.6361 | 7 → 5 |
| `obstacle_pillar_shifted` | 5.5544 | 3.9152 | 29.51% | 9.7607 → 9.2772 | 1.5920 → 1.4468 | 8 → 6 |
| `obstacle_inner_block` | 5.9645 | 4.8415 | 18.83% | 12.6346 → 7.8386 | 1.9293 → 1.9730 | 7 → 7 |
| `efficiency_corridor` | 6.7735 | 3.8956 | 42.49% | 14.7432 → 7.8202 | 1.9752 → 1.4822 | 8 → 6 |
| `soak_test_fault` | 6.7319 | 4.1496 | 38.36% | 13.8906 → 8.6235 | 2.0689 → 1.6597 | 9 → 7 |

## Trade-offs and checks

- **Path length versus joint time.** On the inner rack, raising the staged crossing from 0.285 m to 0.365 m allowed the nearest IK branch to clear the guard. The TCP traveled 43.7 mm farther than the baseline, but the joints rotated 4.7960 rad less. The higher crossing alone saved 0.2411 s over the preceding iteration. Those heights came from the scan and the module dimensions.
- **Clearance versus stops.** A direct transfer can pass closer to a fixture than a vertical lift. At seed 100, the pillar case reported 1.1 mm minimum clearance. The planner checks every segment with the simulator's swept collision test, including the held module, and executes the checked joints. It tries higher routes and staged detours when shortcuts fail. The checks enforce simulator collision limits without guaranteeing an additional clearance margin. [Planner](../controller/missionController.js#L7)
- **Recovery.** The controller still verifies the held object and compensates for grasp offset. In separate checks, `soak_test_fault` at seeds 1–20 and 77 and `offset_column` at seeds 42, 100 and 101 all recovered with one open and retry, then placed successfully with zero collisions and violations.

## Reproduce

From the repository root, use the original local `candidate/experiments/baseline_metrics.json` saved on 11 December 2026 at 06:23:04 UTC. Git ignores that file. The tables above preserve the comparison for other checkouts.

```sh
npm run benchmark -- --scenario baseline,obstacle_barrier,obstacle_pillar_shifted,obstacle_inner_block,efficiency_corridor,soak_test_fault --runs 2 --seed 100 --compare-baseline
npm run validate -- --level 2
```
