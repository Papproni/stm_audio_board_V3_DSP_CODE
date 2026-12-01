"""Independent circuit-oracle tests; no firmware imports or DSP coefficients."""

import importlib
import importlib.util
import itertools
import math
import unittest

import jcm800_circuit_reference as reference


class GaussianSolverTests(unittest.TestCase):
    def test_complex_pivoting_and_input_preservation(self):
        self.assertIsNotNone(
            importlib.util.find_spec("jcm800_circuit_reference"),
            "The independent circuit reference has not been implemented",
        )
        reference = importlib.import_module("jcm800_circuit_reference")
        matrix = [[0j, 1 + 1j], [2 + 0j, -1j]]
        expected = [1 - 2j, 0.5 + 3j]
        rhs = [sum(a * x for a, x in zip(row, expected)) for row in matrix]
        original = [row[:] for row in matrix]
        original_rhs = rhs[:]
        actual = reference.solve_complex(matrix, rhs)
        for value, wanted in zip(actual, expected):
            self.assertAlmostEqual(abs(value - wanted), 0.0, delta=1e-13)
        self.assertEqual(matrix, original)
        self.assertEqual(rhs, original_rhs)


class NodalCircuitTests(unittest.TestCase):
    def test_schematic_kcl_at_every_unknown_node(self):
        self.assertTrue(callable(getattr(reference, "solve_tone_stack", None)),
                        "Nodal circuit solver is not implemented")
        # These branch equations are written directly from the schematic,
        # independently of the production matrix assembly and pot helper.
        for bass, mid, treble in itertools.product((0.0, 0.5, 1.0), repeat=3):
            rb = max(1.0, bass * 1000000.0)
            rmu = max(1.0, (1.0 - mid) * 22000.0)
            rml = max(1.0, mid * 22000.0)
            rtu = max(1.0, (1.0 - treble) * 220000.0)
            rtl = max(1.0, treble * 220000.0)
            for frequency, source, load in itertools.product(
                    (0.0, 1.0, 82.4, 1000.0, 12000.0, 100000.0),
                    (0.0, 2000.0), (100000.0, 1000000.0, 10000000.0)):
                with self.subTest(bass=bass, mid=mid, treble=treble,
                                  frequency=frequency, source=source, load=load):
                    v = reference.solve_tone_stack(
                        frequency, bass, mid, treble,
                        source_ohms=source, load_ohms=load)
                    s = 2j * math.pi * frequency
                    a, b, c, d, e, f, src = (v[n] for n in "ABCDEFS")
                    currents = {
                        "A": [(a-src)/33000.0, s*22e-9*(a-c), s*22e-9*(a-e)],
                        "B": [s*470e-12*(b-src), (b-f)/rtu],
                        "C": [s*22e-9*(c-a), (c-f)/rtl, (c-d)/rb],
                        "D": [(d-c)/rb, (d-e)/rmu],
                        "E": [s*22e-9*(e-a), (e-d)/rmu, e/rml],
                        "F": [(f-b)/rtu, (f-c)/rtl, f/load],
                    }
                    if source:
                        currents["S"] = [(src-1.0)/source, (src-a)/33000.0,
                                         s*470e-12*(src-b)]
                    else:
                        self.assertEqual(src, 1.0 + 0j)
                    for node, branches in currents.items():
                        self.assertLessEqual(abs(sum(branches)),
                                             2e-15 + 2e-10*sum(map(abs, branches)),
                                             (node, branches, v))


class ResponseInterfaceTests(unittest.TestCase):
    def test_complex_response_is_output_voltage(self):
        self.assertTrue(callable(getattr(reference, "tone_response", None)),
                        "Required complex transfer interface is missing")
        for positions in itertools.product((0.0, 0.5, 1.0), repeat=3):
            for frequency, source, load in ((0.0, 0.0, 1e6),
                                             (1000.0, 0.0, 1e6),
                                             (80.0, 1500.0, 470000.0)):
                expected = reference.solve_tone_stack(
                    frequency, *positions, source_ohms=source, load_ohms=load)["F"]
                actual = reference.tone_response(frequency, *positions, source, load)
                self.assertIsInstance(actual, complex)
                self.assertEqual(actual, expected)

    def test_physical_resistance_interface_matches_normalized_controls(self):
        self.assertTrue(callable(getattr(reference, "tone_response_resistances", None)),
                        "Physical-resistance transfer interface is missing")
        for bass, mid, treble in itertools.product((0.0, 0.37, 1.0), repeat=3):
            # Raw zero-ohm endpoints must be regularized in the physical API.
            physical = dict(bass_ohms=bass*1e6,
                            mid_upper_ohms=(1.0-mid)*22000.0,
                            mid_lower_ohms=mid*22000.0,
                            treble_upper_ohms=(1.0-treble)*220000.0,
                            treble_lower_ohms=treble*220000.0)
            expected = reference.solve_tone_stack(2700.0, bass, mid, treble)["F"]
            actual = reference.tone_response_resistances(2700.0, **physical)
            self.assertEqual(actual, expected)


class PhysicalBehaviorTests(unittest.TestCase):
    def test_pot_fractions_and_regularized_endpoints(self):
        self.assertEqual(reference.pot_resistances(0.0, 0.0, 0.0), {
            "bass_ohms": 1.0, "mid_upper_ohms": 22000.0,
            "mid_lower_ohms": 1.0, "treble_upper_ohms": 220000.0,
            "treble_lower_ohms": 1.0,
        })
        self.assertEqual(reference.pot_resistances(0.5, 0.5, 0.5), {
            "bass_ohms": 500000.0, "mid_upper_ohms": 11000.0,
            "mid_lower_ohms": 11000.0, "treble_upper_ohms": 110000.0,
            "treble_lower_ohms": 110000.0,
        })
        self.assertEqual(reference.pot_resistances(1.0, 1.0, 1.0), {
            "bass_ohms": 1000000.0, "mid_upper_ohms": 1.0,
            "mid_lower_ohms": 22000.0, "treble_upper_ohms": 1.0,
            "treble_lower_ohms": 220000.0,
        })

    def test_mid_wiper_is_not_shorted_to_top(self):
        v = reference.solve_tone_stack(1000.0, 0.5, 0.5, 0.5)
        self.assertGreater(abs(v["D"] - v["E"]), 1e-4)

    def test_dc_is_blocked_for_every_endpoint_combination(self):
        for controls in itertools.product((0.0, 0.5, 1.0), repeat=3):
            for source in (0.0, 2000.0):
                v = reference.solve_tone_stack(0.0, *controls, source_ohms=source)
                self.assertEqual(v["F"], 0j)
                for node in "BCDEF":
                    self.assertEqual(v[node], 0j)
                self.assertAlmostEqual(abs(v["A"]-1.0), 0.0, delta=1e-12)
        low = abs(reference.tone_response(0.001, 0.5, 0.5, 0.5))
        higher = abs(reference.tone_response(1.0, 0.5, 0.5, 0.5))
        self.assertLess(low, higher/100.0)

    def test_finite_passive_voltage_bound_over_wide_sweep(self):
        # This is a bound for THIS grounded passive RC voltage network, not
        # an assertion that every passive network has voltage gain <= 1.
        frequencies = (0.0, 1e-6, 0.01, 1.0, 20.0, 80.0,
                       400.0, 1000.0, 5000.0, 20000.0, 1e6, 1e8)
        for controls in itertools.product((0.0, 0.01, 0.5, 0.99, 1.0), repeat=3):
            for frequency, source in itertools.product(frequencies, (0.0, 1000.0, 47000.0)):
                h = reference.tone_response(frequency, *controls, source_ohms=source)
                self.assertTrue(math.isfinite(h.real) and math.isfinite(h.imag),
                                (controls, frequency, source, h))
                self.assertLessEqual(abs(h), 1.0+1e-9,
                                     (controls, frequency, source, h))

    def test_each_control_changes_the_response_in_its_band(self):
        self.assertGreater(abs(reference.tone_response(80.0, 1.0, 0.5, 0.5)),
                           abs(reference.tone_response(80.0, 0.0, 0.5, 0.5)))
        self.assertGreater(abs(reference.tone_response(500.0, 0.5, 1.0, 0.5)),
                           abs(reference.tone_response(500.0, 0.5, 0.0, 0.5)))
        self.assertGreater(abs(reference.tone_response(10000.0, 0.5, 0.5, 1.0)),
                           abs(reference.tone_response(10000.0, 0.5, 0.5, 0.0)))

    def test_control_pairs_have_nonseparable_interactions(self):
        # Independent cascaded knob gains would give H11*H00/(H10*H01)=1.
        for first, second in itertools.combinations(range(3), 2):
            deviations = []
            for frequency in (100.0, 500.0, 2500.0):
                values = {}
                for a, b in itertools.product((0.1, 0.9), repeat=2):
                    controls = [0.5, 0.5, 0.5]
                    controls[first], controls[second] = a, b
                    values[a, b] = reference.tone_response(frequency, *controls)
                ratio = (values[0.9, 0.9]*values[0.1, 0.1]
                         / (values[0.9, 0.1]*values[0.1, 0.9]))
                deviations.append(abs(ratio-1.0))
            self.assertGreater(max(deviations), 1e-3, (first, second, deviations))

    def test_source_and_output_loading_are_not_ignored(self):
        ideal = reference.tone_response(1000.0, 0.5, 0.5, 0.5)
        finite = reference.tone_response(1000.0, 0.5, 0.5, 0.5, source_ohms=10000.0)
        loaded = reference.tone_response(1000.0, 0.5, 0.5, 0.5, load_ohms=100000.0)
        self.assertLess(abs(finite), abs(ideal))
        self.assertLess(abs(loaded), abs(ideal))
        self.assertGreater(abs(ideal-finite), 0.01)
        self.assertGreater(abs(ideal-loaded), 0.01)


class InvalidInputTests(unittest.TestCase):
    def test_controls_reject_out_of_range_and_nonfinite(self):
        for index in range(3):
            for bad in (-0.01, 1.01, float("nan"), float("inf"), -float("inf")):
                controls = [0.5, 0.5, 0.5]
                controls[index] = bad
                with self.subTest(index=index, bad=bad), self.assertRaises(ValueError):
                    reference.tone_response(1000.0, *controls)

    def test_frequency_source_and_load_reject_nonphysical_values(self):
        for bad in (-1.0, float("nan"), float("inf")):
            with self.subTest(frequency=bad), self.assertRaises(ValueError):
                reference.tone_response(bad, 0.5, 0.5, 0.5)
            with self.subTest(source=bad), self.assertRaises(ValueError):
                reference.tone_response(1000.0, 0.5, 0.5, 0.5, source_ohms=bad)
        for bad in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(load=bad), self.assertRaises(ValueError):
                reference.tone_response(1000.0, 0.5, 0.5, 0.5, load_ohms=bad)

    def test_physical_segments_reject_negative_and_nonfinite(self):
        physical = reference.pot_resistances(0.5, 0.5, 0.5)
        for name in physical:
            for bad in (-1.0, float("nan"), float("inf")):
                invalid = dict(physical, **{name: bad})
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    reference.tone_response_resistances(1000.0, **invalid)

    def test_singular_or_wrong_size_linear_system_raises(self):
        for matrix, rhs in (([[1, 2], [2, 4]], [1, 2]),
                            ([[1, 2]], [1]), ([[1]], [1, 2])):
            with self.assertRaises(ValueError):
                reference.solve_complex(matrix, rhs)


if __name__ == "__main__":
    unittest.main()
