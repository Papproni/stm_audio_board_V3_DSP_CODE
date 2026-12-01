"""Guard both preset navigation paths against stale intercom bypass state."""
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "SAB_effects/Src/SAB_fx_manager.c"


class PresetBypassSyncTest(unittest.TestCase):
    def test_preset_navigation_preserves_and_applies_active_mode(self):
        text = SOURCE.read_text(encoding="utf-8")
        for name, next_signature in (
            ("SAB_preset_up_pressed", "inline void  SAB_preset_down_pressed("),
            ("SAB_preset_down_pressed", "inline void SAB_fx_manager_process("),
        ):
            with self.subTest(name=name):
                body = text.split(f"inline void  {name}(", 1)[1].split(next_signature, 1)[0]
                self.assertIn("fx_active_modes_ten mode_en = self->preset_mode_st.preset_mode_en;", body)
                self.assertNotIn("self->preset_mode_st.preset_mode_en = PRESET_MODE_A;", body)
                self.assertIn("SAB_load_current_config(self);\n        SAB_set_preset_mode(self, mode_en);", body)

    def test_effect_name_change_preserves_requested_bypass_state(self):
        text = SOURCE.read_text(encoding="utf-8")
        marker = (
            "if(0 != strcmp(slot_ptr[i].name, "
            "self->fx_instances[i]->intercom_fx_data.name)){"
        )
        changed_name_branch = text.split(marker, 1)[1].split("}else{", 1)[0]
        self.assertIn("strcpy(self->current_preset_config_st.fx_names[i],slot_ptr[i].name);", changed_name_branch)
        self.assertIn("current_bypass->fx_states_aen[i] = slot_ptr[i].fx_state_en;", changed_name_branch)


if __name__ == "__main__":
    unittest.main()
