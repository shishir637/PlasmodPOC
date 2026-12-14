# Plasmod's own quickstart (README), pointed at the plasmod container.
import sys
from pyplasmod import EasyPlasmod
base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:19530"
with EasyPlasmod(base_url=base) as client:
    result = client.search(query_text="hello", workspace_id="demo", top_k=3)
    print("objects:", result["objects"])
    print("keys:", sorted(result.keys()))
