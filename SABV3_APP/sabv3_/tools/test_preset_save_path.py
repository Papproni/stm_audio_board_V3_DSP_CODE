"""Guard the CDC preset-save path through flash commit."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FX_SOURCE = ROOT / "SAB_effects/Src/SAB_fx_manager.c"
FX_HEADER = ROOT / "SAB_effects/Inc/SAB_fx_manager.h"
CDC_SOURCE = ROOT / "Core/Src/sab_cdc_handler.c"


class PresetSavePathTest(unittest.TestCase):
    def test_save_snapshots_active_mode_and_commits_aligned_flash_image(self):
        source = FX_SOURCE.read_text(encoding="utf-8")
        header = FX_HEADER.read_text(encoding="utf-8")

        self.assertIn("uint32_t SAB_save_preset_to_flash(", header)
        body = source.split("SAB_save_preset_to_flash(", 1)[1].split(
            "int32_t prev_preset_num_u32", 1
        )[0]
        self.assertIn("fx_active_modes_ten current_mode = self->preset_mode_st.preset_mode_en;", body)
        self.assertIn("current_bypass->fx_states_aen[i] = slot_ptr[i].fx_state_en;", body)
        self.assertIn("current_bypass->loop_bypass_un", body)
        self.assertIn("SAB_PRESET_SAVE_STAGE_WORDS", body)
        self.assertIn("return flash_save_err_u32;", body)
        self.assertIn("SAB_PRESET_SAVE_STAGE_WORDS", source)
        self.assertIn("aligned(32)", source)

    def test_cdc_save_waits_for_flash_commit_and_reports_failure(self):
        source = CDC_SOURCE.read_text(encoding="utf-8")
        body = source.split("case SABQ_CMD_SAVE_PRESET:", 1)[1].split(
            "case SABQ_CMD_FW_UPDATE_REQ:", 1
        )[0]
        self.assertIn("SAB_save_preset_to_flash(&SAB_fx_manager_st)", body)
        self.assertIn("SABQ_STATUS_INTERNAL", body)
        self.assertNotIn("save_cmd", body)
        self.assertLess(
            body.index("SAB_save_preset_to_flash(&SAB_fx_manager_st)"),
            body.index("q_send_response("),
        )


if __name__ == "__main__":
    unittest.main()
