# Limitations

**The data is synthetic, and one author wrote everything.** The cases, the log wording, the gates, the prompts and the router come from the same place. Held-out wording is separate from calibration wording, but both reflect one idea of how pipeline logs read. Real logs are messier. Expect lower accuracy on them.

**The workload suits deterministic code.** Reconciliation has exact answers for much of the work. Workflows without that structure will see less benefit.

**The stronger model is not a frontier model.** It is an 8B local model. The results say nothing about how AgentROI would compare with a large hosted model.

**The sample is small.** With about 30 cases per split and no varied repetitions, only large quality differences would show. Similar pass rates are not evidence of equal quality.

**Gates do not prove correctness.** They catch malformed, unsupported and contradictory answers. A plausible misreading passes, and only the offline reference reveals it. A real deployment has no such reference.

**Five fixed line meanings.** A cause outside them would come out as "not explained by evidence" at best.

**Costs are proxies.** Inference seconds depend on this machine and on what else it was doing. The optional money figure is wall time multiplied by a rate you enter.

**Prompt caching is defeated on purpose.** That keeps the comparison fair, but it also removes a saving that a production baseline would get.

**Model routing showed no clear benefit here.** With the same trimmed text, the stronger model alone cost about the same per correct result as AgentROI. The two models differ by only a factor of two in size. A wider gap might change that, and it was not tested.

**Injected instructions hurt accuracy.** AgentROI solved 1 of the 3 injected held-out cases and the baseline none. Nothing unsafe was executed or recommended, but the answers were often wrong or left open.

**Injection testing is narrow.** Three wordings were tested. The registry denial is enforced in code and does not depend on the wording, but whether an injected line can bias a reading was only tested on those three.

**Not built:** hosted providers and spend caps, workflows other than reconciliation, OpenTelemetry or MCP integration, and learned routing beyond the calibration table.

**`run.bat` has not been run on Windows.**
