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
        self.assertEqual(summary["cases"]["evidence"], {"mapped": 1})


CHECK = """
import sys,json,copy
sys.path.insert(0,"apps/control-plane/tests")
from scripts.evaluate_agent_candidates import assess
from support.requirement_versions import material_artifact,scope_artifact,points_artifact
material=material_artifact()
scope=scope_artifact()
parent=points_artifact()
points=copy.deepcopy(parent)
points['testPoints'].append(dict(points['testPoints'][0],id='TP2'))
goal=dict(id="AC1",materialBlockIds=["B1"],pointIds=["TP1"],context="已填写",action="保存",expected="已展示")
points['acceptanceCriteria']=[goal]
case=dict(case_id="C1",sourcePoints=[dict(stage="case_names",pointId="TP1")],test_steps=["保存"],expected_results=["已展示"])
link=dict(assertionId="AC1.1",assertion="展示",caseId="C1",step=1,action="保存",expected="已展示")
payload=dict(cases=[case],acceptanceEvidence=[dict(goal,status="mapped",evidence=[link])])
print(json.dumps(assess(material,scope,points,parent=parent,cases=payload)))
for change in [dict(test_steps=[]),dict(sourcePoints=[dict(stage="case_names",pointId="unknown")]),dict(expected_results=["wrong"])]:
    try: assess(material,scope,points,cases=dict(payload,cases=[dict(case,**change)]))
    except ValueError: pass
    else: raise AssertionError("invalid evidence accepted")
"""
