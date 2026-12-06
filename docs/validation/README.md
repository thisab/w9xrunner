# M2 hardware result records

Raw output of `hwtests/m2.py` (one JSON object per line, `"level": "hardware"`), copied
from the local `build/m2/` directory. Summarized in [../VALIDATION.md](../VALIDATION.md)
§4.2.

| File | Contents |
|---|---|
| `m2-results-20261206-104419.jsonl` | H01–H09, H18 (28 records) |
| `m2-results-20261206-104640.jsonl` | H20: the original output-comparison record (`fail`, caused by a driver filter defect) and the appended re-evaluation record (`pass`), both kept |

The records are unchanged except for one substitution, applied so that no lab detail is
tracked: the GVFS share root in the H01 record (which contains the server name) is
replaced by `<GVFS share root>`.
