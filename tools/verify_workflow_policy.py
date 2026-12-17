"""Assert every canonical workflow is explicit, except scoped non-render integration CI."""
from pathlib import Path
import re
def main():
    root=Path(__file__).resolve().parents[1]/".github/workflows"
    for path in sorted(root.glob("*.yml")):
        text=path.read_text();m=re.search(r"(?m)^on:\s*\n([\s\S]*?)(?=^\w[^\n]*:|\Z)",text)
        if not m:raise ValueError("unrecognized workflow trigger: "+path.name)
        events=re.findall(r"(?m)^  ([a-z_]+):",m.group(1))
        if path.name=="godrender-stack-upgrade-contracts.yml":
            if events!=["push"] or "branches: [integration/native-scene-orchestration, integration/unified-render-stack]" not in m.group(1):
                raise ValueError("non-render tests must remain branch-scoped")
        elif events!=["workflow_dispatch"]:raise ValueError("automatic compute trigger: "+path.name)
    print("PUBLICATION-ONLY WORKFLOW POLICY PASS")
if __name__=="__main__":main()
