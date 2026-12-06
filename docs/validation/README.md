# M2 hardware result records

Raw output of `hwtests/m2.py` (one JSON object per line, `"level": "hardware"`), copied
from the local `build/m2/` directory. Summarized in [../VALIDATION.md](../VALIDATION.md)
§4.

| File | Contents |
|---|---|
| `m2-results-20261206-104419.jsonl` | H01–H09, H18 (28 records) |
| `m2-results-20261206-110111.jsonl` | H17 (1 record, operator's answers; unchanged) |
| `m2-results-20261206-111039.jsonl` | H10, first run (4 records, unchanged): two `fail` verdicts caused by the D-029 defects, kept as recorded (VALIDATION.md §4.4) |
| `m2-results-20261206-112500.jsonl` | H04-MAX and H10 rerun on the validated build (6 records, unchanged): all pass (VALIDATION.md §4.5) |
| `m2-results-20261206-104640.jsonl` | H20: the original output-comparison record (`fail`, caused by a driver filter defect) and the appended re-evaluation record (`pass`), both kept |

The records are unchanged except for one substitution, applied so that no lab detail is
tracked: the GVFS share root in the H01 record (which contains the server name) is
replaced by `<GVFS share root>`.
