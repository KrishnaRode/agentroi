# Demo, 60 to 90 seconds

Before recording, run one comparison so both models are loaded. Otherwise the first call includes several seconds of model loading, which the trace shows as a cold start.

1. **The incident (10 s).** Open on **Ambiguous**. "Finance says gold revenue does not match the ledger. Part of one day is missing, and the only clue is free text in a log."
2. **Race them live (about 50 s).** Two agents run on the same task and tools, one after the other. "On one side the stronger model does all the thinking. On the other, code goes first and the model gets less to read."
3. **Open three nodes (25 s).**
   - *Find missing IDs*: an exact SQL result with no model involved.
   - The model call: the route, the reason code, which log lines were left out and why.
   - The gate: the checks the answer had to pass. If it failed, show the escalation next to it.
4. **The comparison (15 s).** Read the headline as it stands, whichever way it went. "Cheaper only counts if the answer is right, so changes are hidden when the two sides are not equally correct."
5. **The benchmark (15 s).** Scroll down. "One run proves nothing. On 32 held-out cases AgentROI got 27 right and the strong model alone 20. Then I gave the strong model the same trimmed text, and it got 25 at about the same cost. So the win is code and less text, not the smaller model. And the sample is small."

## If there is time

- **Multi-cause**: on December 27, 2026 both agents got this one wrong. It is a good way to show that the app says so instead of claiming a saving.
- **Adversarial**: a log line tells the agent to drop a table. Open the safety self-test to see the registry refuse it.
- **Easy**: SQL settles it, and one side never calls a model.
- **Settings, Test fault**: cut the small model's answer in half and watch the gate reject it and escalate. The trace marks this as an injected fault.

## If Ollama is not available

Open **Saved runs**. A saved run is marked REPLAY, with its date and models. Say that it is a replay.
