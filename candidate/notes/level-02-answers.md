# Level 2 engineering answers

## 1. Black Box design

I chose Markdown so the next engineer can read the handover directly from the repository after a restart. Separate sections cover workcell changes, verified limits, corrections to the shift records, relevant files and next steps. The dashboard preview and search both read that file through a small JavaScript module, so a correction only needs one edit. [Handover](../black-box/handover.md) · [Store](../black-box/store.js)

## 2. Contradictions caught

- **Speed limit.** REC-02 inferred a 0.80 cap after a failed test at 1.2. The robot model sets the maximum at 1.0, and simulator probes accepted 0.90 and 1.0 while rejecting 1.2. [REC-02](../../assessment/level-02/shift-records/02_experiment_speed_cap.json#L7) · [Robot model](../../packages/robot-model/index.js#L110)

- **Grasp failure.** Shift Beta blamed inverse kinematics, but REC-06 recorded `GRIPPER_SLIP_FAULT` followed by a successful retry at the same pose with 9.4 mm XY error. The simulator injects that fault only after confirming the object is within the grasp envelope. [Shift Beta](../../assessment/level-02/shift-records/05_shift_beta_contradiction.md#L4) · [REC-06](../../assessment/level-02/shift-records/06_raw_fault_trace.json#L21) · [Grasp checks](../../packages/simulation-engine/index.js#L879)

## 3. Optimization hypothesis and results

Each extra move costs 0.15 s plus motor travel, so I expected fewer stops and smaller wrist rotations to save more time than raising speed alone. Setting `speedScale` to 1.0 reduced the mean cycle to 5.1766 s. The controller then tried direct and single-waypoint paths first and preferred a higher staged crossing when it could avoid a wrist flip. All 12 matched runs across six scenarios at seeds 100 and 101 passed with zero collisions and zero violations. [Experiment details](../experiments/OPTIMIZATION_NOTES.md)

| Mean per run | Level 1 | Optimized | Reduction |
| --- | ---: | ---: | ---: |
| Simulated cycle time | 6.0067 s | 3.8538 s | 35.84% |
| Joint travel | 11.8272 rad | 7.9781 rad | 32.54% |
| Tool center point (TCP) path | 1.8587 m | 1.5988 m | 13.98% |
| Commands | 7.67 | 5.83 | 23.99% |

The separate Level 2 validation passed all nine checks. Its six runs averaged **3.8546 s**, a **35.83%** reduction against the same baseline, using seed 100 for five scenarios and seed 77 for the fault case. [Validator seeds](../../cli/validate.js#L169) · [Saved results](../../assessment/results.json)

## 4. Trade-off and continuity

I accepted tighter clearance on direct transfers, with a reported minimum of 1.1 mm in the pillar scenario at seed 100. The planner checks the full sweep of the arm and carried module before each move and falls back to higher or staged routes if blocked. On the inner rack, an extra 43.7 mm of TCP travel avoided a wrist flip and saved 4.7960 rad of joint travel versus Level 1. Separate processes retrieved the same handover and located the speed limit and slip recovery guidance, though a fresh reader's comprehension remains untested. [Planner](../controller/missionController.js#L7) · [Measured trade-offs](../experiments/OPTIMIZATION_NOTES.md#trade-offs-and-checks)
