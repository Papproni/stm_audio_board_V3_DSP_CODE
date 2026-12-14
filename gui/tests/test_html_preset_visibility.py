"""The HTML console must show whether restored effects are actually active."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

HTML = Path(__file__).resolve().parents[1] / "web/multieffect.html"


class PresetVisibilityTest(unittest.TestCase):
    def test_saved_bank_and_active_patch_are_explicit(self):
        html = HTML.read_text(encoding="utf-8")
        match = re.search(r"/\* preset-visibility start \*/(.*?)/\* preset-visibility end \*/", html, re.S)
        self.assertIsNotNone(match, "missing preset visibility helpers")
        bank = bytearray([255] * (45 * 324))
        for record, slot, name in ((0, 0, b"Flanger"), (0, 1, b"MarkIIc"),
                                   (1, 1, b"Fuzz"), (1, 2, b"Boost")):
            start = record * 324 + slot * 10
            bank[start:start + len(name)] = name
            bank[start + len(name)] = 0
        bank[264 + 15 + 3:264 + 15 + 5] = bytes([0, 0])
        bank[324 + 264 + 3 + 2] = 1
        script = match.group(1) + "\n" + f"""
const bank = Uint8Array.from({json.dumps(list(bank))});
const summary = inspectPresetBank(bank);
const active = describeActivePatch({{major:65,minor:1,mode:1}},
  [[{{name:'Flanger',state:0}},{{name:'MarkIIc',state:0}},{{name:'NONE',state:255}}]], [1,1,1]);
const off = describeActivePatch({{major:65,minor:2,mode:0}},
  [[{{name:'NONE',state:0}},{{name:'Fuzz',state:255}},{{name:'Boost',state:1}}]], [1,1,1]);
console.log(JSON.stringify({{summary,active,off}}));
"""
        with tempfile.TemporaryDirectory(dir=Path.home() / "AppData/Local/hermes/cache/scratch") as tmp:
            path = Path(tmp) / "preset-visibility.js"
            path.write_text(script, encoding="utf-8")
            result = subprocess.run(["node", str(path)], capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        self.assertEqual([r["label"] for r in data["summary"]], ["A1", "A2"])
        self.assertEqual(data["summary"][0]["modes"][1]["on"], ["Flanger", "MarkIIc"])
        self.assertEqual(data["summary"][1]["modes"][0]["on"], [])
        self.assertIn("Flanger ON", data["active"])
        self.assertIn("MarkIIc ON", data["active"])
        self.assertIn("Fuzz OFF", data["off"])
        self.assertIn("Boost OFF", data["off"])
        self.assertIn("L12/L23/L34 open", data["active"])
        self.assertIn("L1 → OUT1", data["active"])

    def test_store_rejects_unknown_layout(self):
        html = HTML.read_text(encoding="utf-8")
        code = re.search(r"/\* preset-visibility start \*/(.*?)/\* preset-visibility end \*/", html, re.S).group(1)
        result = subprocess.run(["node", "-e", code + "\ntry{inspectPresetBank(new Uint8Array(5));process.exit(2)}catch(e){console.log(e.message)}"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("unsupported", result.stdout)

    def test_live_backup_saves_before_reading_flash_and_aborts_on_failure(self):
        html = HTML.read_text(encoding="utf-8")
        code = re.search(r"/\* preset-visibility start \*/(.*?)/\* preset-visibility end \*/", html, re.S).group(1)
        script = code + """
async function check(){
  const calls=[];
  const device={savePreset:async()=>{calls.push('save')},
    getPresetSavefile:async()=>{calls.push('read');return new Uint8Array([1,2])}};
  const raw=await backupPresetBank(device,true);
  if(calls.join(',')!=='save,read'||raw.length!==2)throw Error('live backup did not save then read');
  calls.length=0;
  await backupPresetBank(device,false);
  if(calls.join(',')!=='read')throw Error('flash-only backup must not write');
  calls.length=0;
  device.savePreset=async()=>{calls.push('save');throw Error('flash failed')};
  try{await backupPresetBank(device,true);throw Error('did not reject failed save')}
  catch(e){if(e.message!=='flash failed'||calls.join(',')!=='save')throw e}
  console.log('backup order verified');
}
check().catch(e=>{console.error(e);process.exitCode=1});
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("backup order verified", result.stdout)

    def test_live_backup_rejects_store_that_does_not_contain_live_slot(self):
        html = HTML.read_text(encoding="utf-8")
        code = re.search(r"/\* preset-visibility start \*/(.*?)/\* preset-visibility end \*/", html, re.S).group(1)
        script = code + """
const raw=new Uint8Array(14580).fill(255);
raw.set([70,108,97,110,103,101,114,0],0); // saved A1 slot 1 = Flanger
const live={preset:{major:65,minor:1,mode:1},loops:[
  [{name:'Boost',state:0},{name:'NONE',state:255},{name:'NONE',state:255}],
  ...Array.from({length:3},()=>Array.from({length:3},()=>({name:'NONE',state:255})))],
  bypass:[1,1,1]};
try{assertLivePresetInBank(raw,live);throw Error('mismatched backup accepted')}
catch(e){if(!e.message.includes('does not contain'))throw e}
raw.set([66,111,111,115,116,0,255,255,255,255],0);
raw[264+15+3]=0;
assertLivePresetInBank(raw,live);
live.loops[0][0]={name:'NONE',state:0};
live.loops[0][1]={name:'Boost',state:0};
try{assertLivePresetInBank(raw,live);throw Error('saved slot 1 accepted as live slot 2')}
catch(e){if(!e.message.includes('does not contain'))throw e}
console.log('live bank comparison verified');
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
