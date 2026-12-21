"""Exercise the offline evaluator with synthetic platform fixtures only."""

import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "apps/control-plane"


class AgentQuality(unittest.TestCase):
    def test_point_revision_and_case_evidence(self):
        result = subprocess.run(
            [CONTROL / ".venv/bin/python", "-c", CHECK],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        summary = json.loads(result.stdout)
        self.assertEqual(summary["points"]["duplicates"], 1)
        self.assertEqual(
            summary["revision"]["testPoints"],
            dict(removed=[], changed=[], added=["TP2"]),
        )
        self.assertEqual(summary["cases"]["points"]["missing"], ["TP2"])
        self.assertEqual(summary["cases"]["evidence"], {"mapped": 1, "excluded": 1})


CHECK = """
import sys,json,copy
sys.path.insert(0,"apps/control-plane/tests")
from scripts.evaluate_agent_candidates import assess
from support.requirement_versions import material_artifact,scope_artifact,points_artifact
material=material_artifact()
scope=scope_artifact()
parent=points_artifact()
points=copy.deepcopy(parent)
tp2=copy.deepcopy(points['testPoints'][0])
tp2['id']='TP2'
tp2['assertions']=[dict(id='TP2.a1',check='已展示',materialBlockIds=['B1'],exclusionReason='暂缓')]
points['testPoints'].append(tp2)
tp1=points['testPoints'][0]
a1=tp1['assertions'][0]
case=dict(case_id="C1",sourcePoints=[dict(stage="case_names",pointId=tp1['id'])],test_steps=["保存"],expected_results=["已展示"])
link=dict(caseId="C1",step=1,action="保存",expected="已展示")
payload=dict(
    cases=[case],
    assertionEvidence=[
        dict(assertionId=a1['id'],pointId=tp1['id'],check=a1['check'],materialBlockIds=a1['materialBlockIds'],status="mapped",evidence=[link]),
        dict(assertionId='TP2.a1',pointId='TP2',check='已展示',materialBlockIds=['B1'],status="excluded",exclusionReason='暂缓',evidence=[]),
    ],
)
print(json.dumps(assess(material,scope,points,parent=parent,cases=payload)))
for change in [dict(test_steps=[]),dict(sourcePoints=[dict(stage="case_names",pointId="unknown")]),dict(expected_results=["wrong"])]:
    try: assess(material,scope,points,cases=dict(payload,cases=[dict(case,**change)]))
    except ValueError: pass
    else: raise AssertionError("invalid evidence accepted")
"""
