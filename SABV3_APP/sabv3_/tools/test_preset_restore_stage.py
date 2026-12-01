"""Guard flashword alignment and padding for full-bank restore writes."""
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "SAB_effects/Src/SAB_fx_manager.c"


class PresetRestoreStageTest(unittest.TestCase):
    def test_restore_staging_is_aligned_padded_and_written_in_flashwords(self):
        text = SOURCE.read_text(encoding="utf-8")
        declaration = text.split("static uint8_t SAB_preset_restore_stage[", 1)[1].split(";", 1)[0]
        self.assertIn("__attribute__((aligned(32)))", declaration)

        begin = text.split("uint8_t SAB_preset_restore_begin(", 1)[1].split(
            "uint8_t SAB_preset_restore_chunk(", 1
        )[0]
        self.assertIn(
            "memset(SAB_preset_restore_stage, 0xFF, sizeof(SAB_preset_restore_stage));",
            begin,
        )

        commit = text.split("uint8_t SAB_preset_restore_commit(", 1)[1].split(
            "// ==================== TUNER MODE", 1
        )[0]
        write_call = commit.split("flash_err_u32 = Flash_Write_Data(", 1)[1].split(");", 1)[0]
        self.assertIn("(uint16_t)SAB_PRESET_RESTORE_STAGE_WORDS", write_call)
        self.assertNotIn("SAB_preset_restore_st.size_u32 / 4U", write_call)


if __name__ == "__main__":
    unittest.main()
