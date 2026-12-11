function requireSuccess(result) {
  if (!result.ok) throw new Error(`${result.code}: ${result.message}`);
  return result.data;
}

// Plan the whole leg before moving. Each accepted branch seeds the next solve.
function planLeg(tools, startJoints, waypoints, yaw) {
  const path = [];
  let fromJoints = startJoints;
  for (const position of waypoints) {
    const ik = tools.solveIK({ position, yaw }, { seedJoints: fromJoints });
    if (!ik.ok) return null;

    const branch = ik.data.allSolutions.find(({ joints }) => {
      const sweep = tools.checkCollision({ fromJoints, toJoints: joints });
      return sweep.ok && !sweep.data.colliding;
    });
    if (!branch) return null;
    path.push(branch.joints);
    fromJoints = branch.joints;
  }
  return path;
}

// Candidate bends lie at the midpoint or to either side of a scanned obstacle.
function* crossingPoints(start, target, obstacles, size) {
  const dx = target[0] - start[0];
  const dy = target[1] - start[1];
  const length = Math.hypot(dx, dy);
  if (!length) return;
  yield [start[0] + dx / 2, start[1] + dy / 2];

  const payloadRadius = Math.hypot(size[0], size[1]) / 2;
  for (const obstacle of obstacles) {
    const [x, y] = obstacle.position;
    const radius = obstacle.radius ?? Math.hypot(obstacle.size[0], obstacle.size[1]) / 2;
    const offset = radius + 2 * payloadRadius;
    for (const side of [1, -1]) {
      yield [x - side * offset * dy / length, y + side * offset * dx / length];
    }
  }
}

function* waypointPlans(env, state, object, target) {
  yield [target];

  const start = state.endEffectorPose.position;
  const carrying = state.gripper.holdingObjectId === object.id;
  const height = object.size[2];
  const firstZ = (carrying ? Math.max(start[2], target[2]) : target[2]) + height;
  const points = [...crossingPoints(start, target, env.obstacles, object.size)];
  if (carrying) {
    // Avoid a long wrist flip by preferring level crossings above the lowest
    // obstacle. Side routes can pass lower, subject to the same swept checks.
    const tops = env.obstacles.map(o => o.position[2] + (o.height ?? o.size[2]) / 2);
    const overZ = tops.length ? Math.min(...tops) + height / 2 : firstZ;
    for (let z = firstZ; z <= env.workspace.zMax; z += height / 2) {
      for (const [x, y] of points) yield [[x, y, z], target];
      if (z >= overZ) yield [[start[0], start[1], z], [target[0], target[1], z], target];
    }
    // A tall obstacle can leave a lower corridor open away from its footprint.
    for (let z = firstZ; z < overZ && z <= env.workspace.zMax; z += height / 2) {
      yield [[start[0], start[1], z], [target[0], target[1], z], target];
    }
  } else {
    for (let z = firstZ; z <= env.workspace.zMax; z += height / 2) {
      yield [[target[0], target[1], z], target];
      // An early bend can clear overhead equipment before the descent.
      if (z === firstZ) yield [start.map((value, i) => value + (target[i] - value) / 4), target];
    }
  }

  // Keep the staged detours for tight routes that need separate lift and descent.
  for (const [x, y] of points) {
    for (let z = firstZ; z <= env.workspace.zMax; z += height / 2) {
      const waypoints = [[x, y, z], [target[0], target[1], z], target];
      if (carrying) waypoints.unshift([start[0], start[1], z]);
      yield waypoints;
    }
  }
}

function moveLeg(tools, env, state, object, target) {
  for (const waypoints of waypointPlans(env, state, object, target)) {
    const path = planLeg(tools, state.joints, waypoints, object.yaw);
    if (!path) continue;
    for (const joints of path) requireSuccess(tools.moveJoints(joints, { speedScale: 1 }));
    return;
  }
  throw new Error(`No clear route to ${target.join(', ')}`);
}

function grasp(tools, targetId) {
  const maxAttempts = 3;
  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    const result = tools.closeGripper();
    const gripper = requireSuccess(tools.inspectGripper());
    if (result.ok && gripper.holdingObjectId === targetId) return;
    if (result.code !== 'GRIPPER_SLIP_FAULT' || gripper.holdingObjectId) {
      throw new Error(result.message ?? 'Gripper did not capture the target');
    }
    requireSuccess(tools.openGripper());
  }
  throw new Error('Gripper slip persisted through all grasp attempts');
}

export async function runMission(tools, context = {}) {
  const env = requireSuccess(tools.scanEnvironment());
  const { destination } = env;
  const object = env.objects.find(({ id }) => id === destination.targetObjectId);
  if (!object) throw new Error(`Target ${destination.targetObjectId} missing from scan`);

  const initial = requireSuccess(tools.getRobotState());
  moveLeg(tools, env, initial, object, object.position);
  grasp(tools, object.id);

  // Held readings are noise-free. Keeping the same yaw at both ends preserves
  // the measured TCP-to-object offset, even after an off-center grasp.
  const held = requireSuccess(tools.getObjectPose(object.id));
  const pickup = requireSuccess(tools.getRobotState());
  const tcp = pickup.endEffectorPose.position;
  const release = destination.position.map((value, i) => value + tcp[i] - held.position[i]);
  release[2] += 0.005; // Leave 5 mm above the support to avoid contact on descent.
  moveLeg(tools, env, pickup, object, release);

  const released = requireSuccess(tools.openGripper());
  const gripper = requireSuccess(tools.inspectGripper());
  if (released.releasedObjectId !== object.id || gripper.state !== 'open' || gripper.holdingObjectId) {
    throw new Error('Target release could not be confirmed');
  }
  return {
    controller: 'atlas-pick-and-place',
    scenarioId: env.scenarioId,
    seed: context.seed ?? env.seed,
    initialTcp: initial.endEffectorPose.position,
    missionStatus: requireSuccess(tools.getMissionStatus()),
  };
}

export default runMission;
