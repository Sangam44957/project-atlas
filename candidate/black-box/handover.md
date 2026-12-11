# ATLAS-6R · Cell 04 shift handover

**11 December 2026 · Shift Gamma**  
All 12 benchmark runs passed across six scenarios with zero collisions and violations. The Level 1 baseline is saved locally. The optimized controller reduced mean simulated cycle time from 6.0067 s to 3.8538 s (35.84%). [Comparison and trade-offs](../experiments/OPTIMIZATION_NOTES.md) · [Validation record](../../assessment/results.json)

## What changed

- **Cell 04.** On 9 December, maintenance replaced the 0.28 m partition with a 0.42 m barrier, moved Station B 40 mm along +Y and recalibrated the tracker. MC-412 gives a 12 mm upper bound on position error. The public `soak_test_fault` scenario uses 10 mm, sets Station B at Y = 0.38 m and injects one slip. Read each scene with `scanEnvironment()`. [MC-412](../../assessment/level-02/shift-records/04_maintenance_change_order.txt#L5) · [Soak configuration](../../scenarios/public/soak_test_fault.json#L42)
- **New corridor.** In `efficiency_corridor`, the lower baffle reaches 0.28 m and the duct starts at 0.62 m. Raising the tool can bring the wrist or forearm into the duct. Check the entire crossing, including the payload. [Corridor geometry](../../scenarios/public/efficiency_corridor.json#L51) · [Swept checks](../../packages/collision-engine/index.js#L654)

## Verified facts and operating limits

| Topic | What the simulator enforces | Evidence |
| --- | --- | --- |
| Speed and timing | `speedScale` accepts 0.05–1.0 inclusive and defaults to 0.7. Each move adds 0.15 s. Opening or closing the gripper takes 0.35 s. | [Robot model](../../packages/robot-model/index.js#L94) · [Speed check](../../packages/simulation-engine/index.js#L552) |
| Clearance | The wrist-to-tool-center-point (TCP) offset is 140 mm. EM-01 is 80 mm tall. For a centered, upright grasp directly over the 420 mm barrier, the module bottom reaches the barrier top at TCP Z = 460 mm. Allow margin and check the actual swept path, including grasp offset and rotation. | [Shift Alpha](../../assessment/level-02/shift-records/01_shift_alpha_log.md#L5) · [Tool geometry](../../packages/robot-model/index.js#L34) · [Module](../../scenarios/public/soak_test_fault.json#L33) · [Payload geometry](../../packages/collision-engine/index.js#L410) |
| Grasp | XY distance must be ≤32 mm, absolute Z error ≤28 mm and downward alignment ≥0.94. Noise applies to unheld readings. The simulator preserves the offset between the TCP and the grasped object. | [Gripper limits](../../packages/robot-model/index.js#L97) · [Sensor model](../../packages/simulation-engine/index.js#L392) · [Grasp transform](../../packages/simulation-engine/index.js#L938) |
| Placement | A 10 mm horizontal offset alone fits the 25 mm soak-test tolerance. The controller measures the held offset, maintains yaw at pickup and release, and leaves a 5 mm drop. A drop over 45 mm above the object's resting height triggers `UNSAFE_DROP_HEIGHT`. | [REC-07](../../assessment/level-02/shift-records/07_open_questions.md#L5) · [Placement check](../../packages/simulation-engine/index.js#L1073) · [Release check](../../packages/simulation-engine/index.js#L1011) · [Controller](../controller/missionController.js#L117) |

## Outdated and false claims

| Claim from the logs | Finding and correction |
| --- | --- |
| “Z = 0.36 m always clears the barrier.” [Shift Alpha](../../assessment/level-02/shift-records/01_shift_alpha_log.md#L7) | **Outdated.** The upgraded partition reaches 0.42 m. Treat heights as scene-specific. [MC-412](../../assessment/level-02/shift-records/04_maintenance_change_order.txt#L6) · [Barrier](../../scenarios/public/obstacle_barrier.json#L51) |
| “The engine rejects speeds above 0.80.” [REC-02](../../assessment/level-02/shift-records/02_experiment_speed_cap.json#L7) · [Shift Beta](../../assessment/level-02/shift-records/05_shift_beta_contradiction.md#L6) | **False.** REC-02 tested 1.2, which exceeds the actual 1.0 maximum. Both joint and linear moves accept 1.0. [Joint check](../../packages/simulation-engine/index.js#L552) · [Linear check](../../packages/simulation-engine/index.js#L704) |
| “IK missed the object. Rewrite the solver.” [Shift Beta](../../assessment/level-02/shift-records/05_shift_beta_contradiction.md#L4) | **Misdiagnosed.** REC-06 shows a successful approach, `GRIPPER_SLIP_FAULT`, an empty-jaw open and a successful retry at 9.4 mm XY error. The engine checks reach before injecting slip. An out-of-range grasp returns `OBJECT_NOT_IN_RANGE`. [REC-06, events 4–7](../../assessment/level-02/shift-records/06_raw_fault_trace.json#L10) · [Grasp checks](../../packages/simulation-engine/index.js#L879) |
| “Slip recovery still needs implementation.” [MC-412](../../assessment/level-02/shift-records/04_maintenance_change_order.txt#L10) · [REC-07](../../assessment/level-02/shift-records/07_open_questions.md#L4) | **Outdated.** After every close, the controller inspects the held ID. A slip with empty jaws triggers an open and retry in place, up to three total attempts. [Recovery loop](../controller/missionController.js#L93) |
| “Omitting the IK seed always uses home joints.” [REC-03](../../assessment/level-02/shift-records/03_experiment_ik_flip.md#L6) | **Depends on the API.** The raw solver defaults to home. The controller-facing wrapper supplies the current robot joints. For future waypoints, seed with the previous planned joints. [Raw solver](../../packages/kinematics/index.js#L393) · [Tool wrapper](../../packages/robot-tools/index.js#L58) |
| “Matching yaw is required to capture the module.” [MC-412](../../assessment/level-02/shift-records/04_maintenance_change_order.txt#L9) | **False for grasp capture.** The engine checks downward alignment and position. Yaw still affects carried geometry and can be a separate destination requirement. [Capture](../../packages/simulation-engine/index.js#L867) · [Destination criteria](../../packages/simulation-engine/index.js#L1079) |

## Files that matter

- **Edit** [missionController.js](../controller/missionController.js#L7). The controller tries direct motion, then intermediate waypoints derived from the scan. It raises transit points by half the module height and retains staged detours for tight routes. Each waypoint uses `solveIK`, tests candidates in seed-distance order and executes the first clear branch with `moveJoints` at `speedScale: 1.0`.
- **Consult** [kinematics](../../packages/kinematics/index.js#L537) for branch ranking, [collision-engine](../../packages/collision-engine/index.js#L684) for interpolation and [simulation-engine](../../packages/simulation-engine/index.js#L916) for slip injection. Keep the protected packages and public scenarios unchanged.
- **Reproduce** the combined case from [REC-07](../../assessment/level-02/shift-records/07_open_questions.md#L6) with [offset_column.json](../experiments/offset_column.json). Seed 42 passed with shifted stations, a tall column, a low guard, sensor noise and a first-attempt slip. Staggered obstacles requiring several lateral turns remain a planner limitation.

## Next shift

1. **Keep the original baseline.** Compare further changes against the saved `candidate/experiments/baseline_metrics.json` using the same two seeds. The [optimization notes](../experiments/OPTIMIZATION_NOTES.md) include the results for checkouts without this Git-ignored file.

   ```sh
   npm run benchmark -- --scenario baseline,obstacle_barrier,obstacle_pillar_shifted,obstacle_inner_block,efficiency_corridor,soak_test_fault --runs 2 --seed 100 --compare-baseline
   ```

2. **Watch the inner rack.** It has the longest remaining cycle at 4.8415 s. Compare joint travel and TCP distance together when changing the crossing height. Require all 12 runs to pass with zero collisions and violations. [Benchmark metrics](../../cli/benchmark.js#L94)
3. **Recheck recovery and clearance.** Run `npm run sim -- --scenario soak_test_fault --seed 77` and `npm run sim -- --scenario offset_column --seed 42`. Verify the failed close, open and successful retry. Record the measured trade-off, then run `npm run validate -- --level 2`. [Level 2 requirements](../../assessment/level-02/TASK.md)
4. **Keep two claims open.** Confirm the hardware swap with maintenance before marking it complete. Reproduce the reported 1.1 rad saving on `obstacle_pillar_shifted` at seed 42 before quoting it as a measured improvement for this controller. [MC-412](../../assessment/level-02/shift-records/04_maintenance_change_order.txt#L12) · [REC-03](../../assessment/level-02/shift-records/03_experiment_ik_flip.md#L9)
