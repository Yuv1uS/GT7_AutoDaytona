"""Deterministic regression cases for LaunchProof preserved from V7.5."""
from dataclasses import replace
from unittest import TestCase

from core.restart import LaunchProof
from test_baseline import make_sample


def packet(pkg, lap=0, x=0., **kwargs):
    return replace(make_sample(pkg=pkg, lap=lap, **kwargs), x=x, in_gear=True, car_id=111, field_size=20)


class LaunchEvidence(TestCase):
    def test_requires_arm_and_new_moving_packets(self):
        proof = LaunchProof(30, 111, 20)
        self.assertFalse(proof.feed(packet(4), 0, 0.))
        proof.arm("start", packet(5, 31))
        for i in range(3):
            self.assertFalse(proof.feed(packet(6), 0, .05 * i))
        self.assertFalse(proof.feed(packet(7, x=2), 0, .11))
        self.assertTrue(proof.feed(packet(8, x=4), 0, .16))

    def test_replay_loading_pause_and_identity(self):
        proof = LaunchProof(30, 111, 20)
        proof.arm("retry", packet(5, 31))
        for i in range(6):
            self.assertFalse(proof.feed(packet(i + 6, x=i * 2), 0, .05 * i))
        self.assertFalse(proof.feed(packet(12, is_loading=True), 0, .35))
        for i in range(7):
            p = packet(i + 13, x=i * 2)
            for bad in (
                replace(p, car_on_track=False),
                replace(p, is_paused=True),
                replace(p, car_id=222),
                replace(p, total_laps=10),
            ):
                self.assertFalse(proof.feed(bad, 0, .4 + .05 * i))
            self.assertFalse(proof.feed(p, .5, .4 + .05 * i))
        for i in range(3):
            self.assertEqual(proof.feed(packet(i + 20, x=2 * i), 0, 1 + .05 * i), i == 2)
