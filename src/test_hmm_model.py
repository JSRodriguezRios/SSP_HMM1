import unittest

from src.hmm_model import map_states_by_return


class HMMMappingTests(unittest.TestCase):
    def test_maps_highest_return_to_bullish_and_lowest_to_bearish(self):
        mapping = map_states_by_return(
            states=[0, 0, 1, 1, 2, 2],
            returns=[0.02, 0.03, -0.04, -0.02, 0.0, 0.001],
            n_components=3,
        )
        self.assertEqual(mapping.bullish, 0)
        self.assertEqual(mapping.bearish, 1)
        self.assertEqual(mapping.consolidation, 2)


if __name__ == "__main__":
    unittest.main()
