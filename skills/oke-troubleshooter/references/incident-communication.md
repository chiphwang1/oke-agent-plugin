# Evidence-backed incident communication

Use for a technical finding, customer test request, Support handoff or manager
update. Match the requested length and audience. Drafting does not authorize posting
to Slack, email, Jira or an SR. Honor an existing explicit send request when present.

## Technical result

Keep the source inventory and full evidence local; link directly to relevant files
and lines. Distinguish actual incident, customer reproduction and agent lab results.
Include the configured controls, admitted workload resources, changed variables,
observed outcomes, coverage gaps and any interventions. State strongest supported
findings before hypotheses; leave root cause unresolved when evidence is incomplete.
Give watchdog-to-exit, exit-to-runtime and runtime-to-Ready intervals separately
when they explain a prolonged recovery. Do not call a whole collection window outage.

Report current Oracle guidance with an official link and the relevant node sizes.
Distinguish exact documented values, inferred lab candidates and retained customer
settings. Prefer "based on OKE guidance" when a test does not implement the complete
recommendation. Respect no-limit preferences without claiming that omitting limits
is Oracle's recommendation.

## Customer test request

Use this content, adjusted to the evidence (not a mandatory long template):
- Logs establish the failure signature; what remains unresolved.
- Baseline reproduced a similar signature or an exact reproduction, only as justified.
- Incident versus tested settings, with CPU/memory requests distinct from limits.
- Workload outcome and node/runtime outcome; no unobserved claims of continuous health.
- A specific isolated test with the changed setting, retained settings and workload
  conditions. Check remaining allocatable capacity. Ask for UTC times, effective
  config, pod/node outcomes and runtime/kubelet/kernel evidence.
- Validate with the customer workload before production. If evidence is a single
  synthetic trial, do not describe it as a confirmed fix, exact reproduction or
  proof the setting alone prevented recurrence.

Use bullets rather than tables for Slack-friendly copy. Avoid repeating entire
investigation histories. If the user wants a shorter caveat, preserve the distinction
between lab outcome and customer validation instead of deleting it.

## Manager update

One short paragraph: investigation/test completed, strongest finding, recommendation
shared with whom (only if actually shared or stated by the user), and customer
validation/follow-up still needed. Do not claim a message was sent by a tool when
only a draft was produced, or say Support accepted ownership without evidence.

Example pattern:
"I reproduced a similar failure in the lab. The follow-up configuration kept the
node Ready in the test. I've shared the findings and proposed settings with the
account team [only if true]; the customer needs to validate them in their environment."
