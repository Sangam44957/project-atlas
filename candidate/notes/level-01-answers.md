# Level 1 engineering notes

## 1. Language and routing

The JavaScript controller reads the target ID, object pose, destination, workspace and obstacles from the scan. It first tries a direct transfer one module height above the higher endpoint. If any segment fails, it raises the transit points by half a module height and solves the leg again. The barrier and rack cleared after height retries, while the tall column required a lateral waypoint derived from its position and radius.

## 2. Physical limits and swept collisions

The gripper can reach the same endpoint through several joint configurations, each with a different swept path. The planner checks the solutions in seed-distance order, uses the first clear joint vector to seed the next waypoint and passes those exact vectors to `moveJoints`. Planning the transfer after grasping includes the carried module in every sweep.

## 3. Fault and uncertainty recovery

The controller checks the close result and the held object ID. On `GRIPPER_SLIP_FAULT` with empty jaws, it opens and retries in place, with three attempts total. Once the module is held, the controller measures its offset from the gripper tip and compensates at release using the same gripper yaw. Seeds 1 through 20 of `soak_test_fault` each took two grasp attempts and reported zero XY placement error.

## 4. Custom scenario and verification

`offset_column` reverses travel direction and raises the receiving station, with a tall off-center column and a low guard. It passed at seed 42 with zero collisions and violations. A trace of the simulator calls confirmed that the barrier crossing rejected the first IK solution and executed the second solution's checked joint vector. Staggered tall obstacles requiring several successive turns could defeat the planner because each route allows one lateral waypoint.
