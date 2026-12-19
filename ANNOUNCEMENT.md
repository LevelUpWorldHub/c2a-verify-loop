# c2a-verify-loop v0.1.0 (draft announcement)

Level Up World LLC is releasing c2a-verify-loop v0.1.0, an offline prototype that checks generated code deliverables against what they were actually asked to do.

Inspired by the Coding2Anything survey (arXiv:2612.11844), which argues that successful execution does not establish task success, the loop takes a machine-checkable contract, runs each candidate in a restricted subprocess, and then applies an independent requirement verifier. Failed requirements feed a bounded repair loop. Accepted artifacts are promoted locally with a diff and history; tasks that cannot be fixed roll back to the previous version.

This release is standard-library Python, dry-run only, with no network calls and no LLM attached. Its 148 unit tests pass. On 8 synthetic fixture scenarios, 6 of 8 candidates executed cleanly on the first attempt, but only 1 of 8 met every requirement; after bounded repair, 6 of 8 were promoted and 2 rolled back. These figures describe the synthetic fixtures only and say nothing about any real model.

The in-process sandbox is defence in depth, not a security boundary. MIT licensed.
