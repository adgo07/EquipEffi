"""Power correction must name the unit and tell the caller what can be entered."""
import unittest

from equipeffi.application.services.boiler_analysis_service import BoilerAnalysisRequest
from equipeffi.application.services.motor_analysis_service import MotorAnalysisRequest
from equipeffi.application.services.compressor_analysis_service import CompressorAnalysisRequest
from equipeffi.composition import create_boiler_analysis_service, create_compressor_analysis_service, create_motor_analysis_service
from tests.test_motor_hv_application import values as hv_values

COMPRESSOR = dict(category_id="oil_injected_rotary", rated_motor_output_power_kw="1.5",
                  rated_discharge_pressure_mpa="0.3", cooling_method="AIR", specific_power_kw_per_m3_min="5.8")


class PowerCorrectionTests(unittest.TestCase):
    def test_positive_power_help_is_shared_by_single_and_batch_callers(self):
        motor = create_motor_analysis_service(with_persistence=False)
        compressor = create_compressor_analysis_service(with_persistence=False)
        for name, service, constructor, values, field in (
            ("高压", motor, lambda v: MotorAnalysisRequest(v, standard_code="GB 30254-2024"),
             hv_values(), "rated_output_power_kw"),
            ("永磁", motor, lambda v: MotorAnalysisRequest(v, standard_code="GB 30253-2024"),
             dict(category_id="gb30253_lv_vfd", rated_voltage_v="380", rated_output_power_kw="0.65",
                  rated_speed_rpm="550", rated_efficiency_pct="82.125"), "rated_output_power_kw"),
            ("空压机", compressor, CompressorAnalysisRequest, COMPRESSOR, "rated_motor_output_power_kw"),
        ):
            for bad in ("待核对", "-1"):
                with self.subTest(name=name, value=bad):
                    result = service.evaluate(constructor(dict(values) | {field: bad}))
                    self.assertEqual(result.evaluation_status, "INVALID_INPUT")
                    self.assertIn(field, result.invalid_fields)
                    self.assertIn("功率", result.explanation)
                    self.assertIn("kW", result.explanation)
                    self.assertIn("大于0", result.explanation)



    def test_boiler_correction_names_the_percent_point_range(self):
        service = create_boiler_analysis_service(with_persistence=False)
        values = dict(category_id="steam_biomass", fuel="生物质", rated_capacity="10",
                      rated_pressure_mpa="0.1", qnet_kj_kg="9000", efficiency_pct="88")
        for key, value, expected in (("rated_capacity", "-1", ("额定蒸发量", "t/h", "大于0")),
                                     ("qnet_kj_kg", "低热值", ("低位发热量", "kJ/kg", "大于0")),
                                     ("efficiency_pct", "-1", ("热效率", "%", "1至100"))):
            with self.subTest(key=key):
                bad = service.evaluate(BoilerAnalysisRequest(values | {key: value}))
                self.assertEqual(bad.evaluation_status, "INVALID_INPUT")
                for text in expected:
                    self.assertIn(text, bad.explanation)
        self.assertEqual(service.evaluate(BoilerAnalysisRequest(
            values | {"efficiency_pct": "0"})).evaluation_status, "INVALID_INPUT")
