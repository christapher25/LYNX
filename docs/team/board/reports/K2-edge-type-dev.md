Task: K2-edge-type (follow-up to K2, TESTER F2 LOW; BOARD: DEV-B "open LOW xfails on a new branch from main")
Role: DEV-B
Branch: kg/k2-edge-type (from main 2f2124b)
Head SHA: 65c7b30
Result: READY
Date: 2026-12-16

- kg/edges.py write_edges: edge_type is now validated exactly like version (non-empty plain name, letters/digits/_ . -, no "..", must be a str); the check runs before any folder is created.
- tests/test_K2_tester.py: the strict xfail on test_an_edge_type_that_would_leave_the_edges_folder_is_refused is removed (TESTER's file, only the mark; test body unchanged). Added a 13-case parametrised test in tests/invariants/test_kg_edges.py (empty, ".", "..", slashes, "..\\x", "a..b", space, "C:x", "/abs", None, 5) that also asserts nothing is created.
- Mutation proof: validating version only again -> the TESTER test and 13 new cases fail; restored, tree clean.
- Pre-commit full invariants: 949 passed, 1 skipped. Nothing under data/.
