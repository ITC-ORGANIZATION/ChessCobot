import unittest

import numpy as np

from vision.scheduler import VisionScheduler, is_idle_phase, mean_abs_diff


class VisionSchedulerTests(unittest.TestCase):
    def test_no_model_outside_a_game(self):
        scheduler = VisionScheduler(250)
        for phase in ("MENU", "GAME_OVER", "ERROR", "PAUSED", "ROBOT_THINKING", "CALIBRATING"):
            self.assertFalse(scheduler.allowed(phase), phase)
            self.assertFalse(scheduler.due(phase, False, 100.0), phase)

    def test_ready_and_human_turn_are_throttled(self):
        scheduler = VisionScheduler(250)
        self.assertTrue(scheduler.due("HUMAN_TURN", False, 1.0))
        scheduler.mark(1.0)
        self.assertFalse(scheduler.due("HUMAN_TURN", False, 1.10))
        self.assertTrue(scheduler.due("HUMAN_TURN", False, 1.26))
        self.assertTrue(scheduler.due("READY", False, 9.0))

    def test_robot_moving_waits_for_middleware_done(self):
        scheduler = VisionScheduler(0)
        self.assertFalse(scheduler.due("ROBOT_MOVING", False, 5.0))
        self.assertTrue(scheduler.due("ROBOT_MOVING", True, 5.0))

    def test_zero_interval_runs_every_tick(self):
        scheduler = VisionScheduler(0)
        self.assertTrue(scheduler.due("READY", False, 0.0))
        scheduler.mark(0.0)
        self.assertTrue(scheduler.due("READY", False, 0.0))

    def test_reset(self):
        scheduler = VisionScheduler(250)
        scheduler.mark(10.0)
        self.assertFalse(scheduler.due("READY", False, 10.0))
        scheduler.reset()
        self.assertTrue(scheduler.due("READY", False, 10.0))

    def test_bad_interval_falls_back(self):
        self.assertEqual(VisionScheduler("nope").interval_s, 0.25)
        self.assertEqual(VisionScheduler(-5).interval_s, 0.0)

    def test_idle_phases(self):
        self.assertTrue(is_idle_phase("MENU"))
        self.assertTrue(is_idle_phase("GAME_OVER"))
        self.assertTrue(is_idle_phase("ERROR"))
        self.assertFalse(is_idle_phase("HUMAN_TURN"))
        self.assertFalse(is_idle_phase(None))

    def test_mean_abs_diff(self):
        a = np.zeros((10, 10), dtype=np.uint8)
        b = np.zeros((10, 10), dtype=np.uint8)
        self.assertEqual(mean_abs_diff(a, b), 0.0)
        b[:] = 10
        self.assertAlmostEqual(mean_abs_diff(a, b), 10.0)
        self.assertEqual(mean_abs_diff(None, b), 255.0)
        self.assertEqual(mean_abs_diff(a, np.zeros((5, 5), dtype=np.uint8)), 255.0)

    def test_static_scene_skips_inference(self):
        scheduler = VisionScheduler(0, motion_threshold=2.0, heartbeat_s=5.0)
        frame = np.zeros((480, 640), dtype=np.uint8)
        self.assertTrue(scheduler.should_infer("HUMAN_TURN", False, 0.0, None, frame))
        scheduler.mark(0.0)
        self.assertFalse(scheduler.should_infer("HUMAN_TURN", False, 0.1, frame, frame.copy()))

    def test_scene_change_triggers_inference(self):
        scheduler = VisionScheduler(0, motion_threshold=2.0, heartbeat_s=5.0)
        before = np.zeros((480, 640), dtype=np.uint8)
        after = np.full((480, 640), 40, dtype=np.uint8)
        scheduler.mark(0.0)
        self.assertTrue(scheduler.should_infer("HUMAN_TURN", False, 0.1, before, after))

    def test_heartbeat_forces_periodic_inference(self):
        scheduler = VisionScheduler(0, motion_threshold=2.0, heartbeat_s=2.0)
        frame = np.zeros((480, 640), dtype=np.uint8)
        scheduler.mark(0.0)
        self.assertFalse(scheduler.should_infer("HUMAN_TURN", False, 1.9, frame, frame.copy()))
        self.assertTrue(scheduler.should_infer("HUMAN_TURN", False, 2.1, frame, frame.copy()))

    def test_phase_gate_beats_motion_gate(self):
        scheduler = VisionScheduler(0, motion_threshold=0.0, heartbeat_s=0.0)
        before = np.zeros((10, 10), dtype=np.uint8)
        after = np.full((10, 10), 255, dtype=np.uint8)
        for phase in ("MENU", "PAUSED", "ROBOT_THINKING"):
            self.assertFalse(scheduler.should_infer(phase, False, 1.0, before, after), phase)


if __name__ == "__main__":
    unittest.main()
