"""Staged positioning interface around the unchanged GR00T Balance/Walk policy."""

from types import SimpleNamespace

import numpy as np


def staged_groot(env):
    from humanoidbench.controllers.groot_wbc import GrootWBC

    class StagedGroot(GrootWBC):
        decoupled = True

        def reset(self, initialize_pose=False):
            super().reset(initialize_pose=initialize_pose)
            self.fingers = np.array([a for a in range(env.model.nu) if a not in self.acts])
            self.reset_height = float(env.data.xpos[self.pelvis, 2])
            self.height = self.reset_height
            self.root_reference = SimpleNamespace(
                velocity=np.zeros(3),
                position=env.data.xpos[self.pelvis].copy(),
                height_goal=self.height,
            )
            self.height_updated = float(env.data.time)

        def capture_hold_reference(self):
            self.root_reference.position[:] = env.data.xpos[self.pelvis]

        def set_height(self, height):
            if (
                not np.isfinite(height)
                or not self.reset_height - 0.08 <= height <= self.reset_height + 0.04
            ):
                raise ValueError("GR00T height must stay within reset height [-.08,+.04] m")
            if np.linalg.norm(self.velocity) > 1e-9:
                raise ValueError("Stop before adjusting height")
            self.root_reference.height_goal = float(height)

        def set_velocity(self, forward=0.0, lateral=0.0, yaw=0.0):
            command = np.array([forward, lateral, yaw])
            if not np.isfinite(command).all() or np.any(abs(command) > 0.3):
                raise ValueError("GR00T velocity exceeds bounded interface")
            super().set_velocity(forward, lateral, yaw)
            self.root_reference.velocity[:] = command

        def update(self):
            dt = max(0.0, float(env.data.time) - self.height_updated)
            self.height += float(
                np.clip(self.root_reference.height_goal - self.height, -0.03 * dt, 0.03 * dt)
            )
            self.root_reference.position[2] = self.height
            self.height_updated = float(env.data.time)
            super().update()

        def locomotion_observation(self):
            return {
                "control_layout": "decoupled",
                "backend": "groot",
                "height_goal_m": self.root_reference.height_goal,
                "height_reference_m": self.height,
                "height_error_m": self.root_reference.height_goal
                - float(env.data.xpos[self.pelvis, 2]),
                "velocity_command": self.velocity.tolist(),
                "stop_semantics": "Zero requests GR00T Balance; verify measured velocity. No integrated world-position reference.",
            }

    return StagedGroot(env)
