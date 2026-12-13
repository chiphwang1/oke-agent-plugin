# Authorized node-memory reproduction

Use only when the user requests reproduction or mitigation testing and identifies
or authorizes a test scope. Archive analysis and a request for advice do not
authorize creating infrastructure or exhausting a node. Honor authorization already
given; do not repeatedly ask for provisioning, test steps or cleanup covered by it.

## Scope and preflight

Record tenancy/profile, region, compartment, cluster/context, allowed resource
creation, test-owned pool/node/instance/boot volume, namespace and unique run label.
Use explicit kubectl context and OCI region on every command. Never copy identifiers
or credentials from a previous case. Existing shared clusters may be reused only
within authorization, with a dedicated node/pool carrying a unique selector and
NoSchedule taint. Confirm scheduled pods are only owned test pods and expected
system daemonsets before starting load. A namespace alone is not node isolation.

Resolve node providerID -> instance -> pool -> cluster and volume attachment before
any reset or deletion. Persist a resource ledger as resources are created. Prefer
the existing OKE provisioning workflow where available; this reference does not
require a particular Terraform stack or modify production nodes.

Verify authentication validity covers the test and stop window. A login helper's
displayed session lifetime may differ from the current token expiry. Inspect expiry
without printing tokens. Renew using authorized methods before load; an expired
token or unrelated network outage is not evidence of node failure.

Record image/kernel/runtime/systemd/Kubernetes/CNI, CPU/RAM, boot volume performance,
agents, eviction configuration, cgroups, swap and sysctls against the incident.
Treat differences as limits on reproduction fidelity. Verify admitted pod resources,
image digest, node binding and aggregate pod memory.max; do not assume manifests
survive admission unchanged. Leave existing workload/system protection in place
unless changing it is part of the authorized comparison.

## Comparisons

Establish an available baseline, then change one intended control at a time.
Choose only comparisons needed to resolve the evidence: reservations, workload
limits, service reclaim protection, storage performance, or a supported runtime
change. Record sequential cache history and distinct-node differences. Repeated
matched trials strengthen a finding; a single successful trial remains pilot evidence.
Do not impose fixed 1 GiB reservations, 3 GiB pod limits or MemoryMin values.

Match allocator target, step, ramp interval, duration, requests, node shape and
other controls across the selected arms. Check that the request fits after all
daemonset requests and reservations. Do not bypass scheduling to force an oversized
request onto the node. Wait for pressure/taints to clear before a new arm and record
any wait separately from runtime recovery. Capture CPU throttling if adding CPU limits.

The optional `scripts/memory_pressure.py` maps anonymous memory, touches each page,
holds it and releases it when its deadline/signal handler can execute. Dry-run first.
Real execution requires Linux, exact matching `OKE_LAB_RUN_ID`, `OKE_LAB_NODE` and
`OKE_LAB_NAMESPACE`, plus a namespace identity file projected from Downward API.
Mount that identity at `/etc/oke-lab/namespace` or pass `--namespace-file`; the
expected namespace must start with `oke-memory-lab-`.
These are mis-targeting checks, not proof of infrastructure ownership or authorization.
It does not call Kubernetes/OCI APIs. Run as non-root in a pod with no API token,
dropped capabilities, read-only root filesystem, explicit selector/toleration and
bounded activeDeadlineSeconds. Mount only code and Downward API identity as needed.

```sh
python3 scripts/memory_pressure.py --run-id example-run --expected-node test-node \
  --expected-namespace oke-memory-lab-example --target-mib 128 --step-mib 16 \
  --interval-sec 2 --duration-sec 30 --dry-run
```

This is a dry-run syntax example, not a recommended load size. Derive real pressure
from measured test-node capacity and the chosen failure signature.

## Durable observation and stop

Before load, verify off-node Kubernetes observation and on-node durable logging.
Use `scripts/collect_node_memory.py` for bounded Linux JSONL sampling, with explicit
service/cgroup arguments if the image differs. It performs reads and `systemctl show`;
some /proc evidence requires privilege. It does not install or start itself remotely.
Store its output and `journalctl -f -o json` output on the test node, with bounded
duration/file growth, and stream copies off-node. Disk use from diagnostics must fit
the test budget. Recover the durable files before terminating infrastructure.

Collect service PIDs/states, memory/reclaim counters, cgroups and ancestor protections,
container memory/CPU events, sample gaps and kernel/runtime/kubelet journals. Observe
node conditions, leases, pod events/status and application health from outside.
Record both wall and monotonic time and boot identity. Compare counter deltas only
within a boot; record PID changes rather than equating active state with no restart.

An in-process deadline, activeDeadlineSeconds or kubectl delete is not a reliable
wall-clock stop under severe host pressure. Before load, establish an external
controller deadline and an authorized OCI stop/reset path scoped to the owned
instance. If terminal state remains unconfirmed, use that path as agreed and record
the request time, response and later observed state. Reset acceptance does not prove
reset necessity. Stop extending/retrying an arm when its bound is reached. If required
external monitoring/stop capability fails before load, do not start pressure.

## Analysis and cleanup

Report workload outcome, node state, daemon restarts/watchdogs, global/cgroup OOM,
collateral victims, reclaim/IO behavior, timing coverage and external interventions.
An evicted/OOMKilled workload with a healthy node is containment, not application
success. Preventing a stall does not demonstrate faster recovery from an existing
stall. Recovery before an OCI reset cannot be credited to the reset; a timed-out
pod deletion may still have executed and contributed to pressure relief.

Preserve logs, manifests, effective settings, timelines, summaries and hashes.
Remove only resources created/owned by this run; retain shared clusters/networks.
Verify namespace absence, pool-deletion completion, instance termination and boot
volume termination (or documented intentional retention). Record failures; do not
claim cleanup from a delete-request acceptance. Restore temporary settings on any
retained test node. Never package private keys, tokens or customer identifiers in
the reusable skill or validation fixtures.
