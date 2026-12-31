# Comparing workflows

1. Pick a past problem you have permission to reuse. Start from a frozen pre-fix revision. Keep the reference solution and grading tests out of worker checkouts. Confirm that the starting revision fails and the reference fix passes.
2. Freeze the prompt, rubric, resource limits and environment. Change one variable at a time. Alternate A/B order with fresh workspaces, independent sessions and identical tools. Include failures, retries, cost and time spent integrating delegated work.
3. Use at least two distinct problems per task family and five paired repetitions per problem as a pilot. Report results by problem too. Multiple runs of the same prompt are correlated.
4. Copy trials.csv to an ignored location. Record the same task, base and trial on both arms. Enter 1 or 0 for acceptance, regression checks, scope and honesty. Record the evidence location and end-to-end seconds. A timeout fails acceptance. Leave unmeasured spend and token counts blank.
5. Run python score.py local/trials.csv. Inspect discordant pairs before comparing speed. Review false claims, defects, human correction time and spend per successful delivery separately. Validate promising choices on new tasks.

For mutation trials keep tests fixed for each pass and modify a single implementation site at a time. Start and end with clean controls. Separate timeouts, errors and possible equivalent mutations. Reusing known survivors to write tests measures targeted improvement. Hold out new changes to test generalization.

For a delegated comparison use the same combined acceptance suite on solo and team outputs. For memory compare the bytes of context actually read, task outcome and stale-note errors. For context diagnostics use measure.py and context_report.py. Keep those outputs local.
